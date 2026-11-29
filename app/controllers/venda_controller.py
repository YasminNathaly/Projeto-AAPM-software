from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.associado import Associado
from app.models.produto import Produto
from app.models.variacao import VariacaoProduto
from app.models.venda import ItemVenda, Venda


def _formatar_data_venda(valor):
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        return valor.isoformat()
    return str(valor)


def _normalizar_cliente(dados):
    if hasattr(dados, "model_dump"):
        payload = dados.model_dump()
    elif isinstance(dados, dict):
        payload = dados
    else:
        payload = {}

    cliente = (
        payload.get("cliente")
        or payload.get("comprador")
        or payload.get("nome_cliente")
        or "Cliente Não Informado"
    )
    return str(cliente).strip() or "Cliente Não Informado"


def _normalizar_itens(dados):
    if hasattr(dados, "model_dump"):
        payload = dados.model_dump()
    elif isinstance(dados, dict):
        payload = dados
    else:
        payload = {}

    itens = payload.get("itens")
    if itens:
        return itens

    produto_id = payload.get("produto_id")
    quantidade = payload.get("quantidade") or 1
    if produto_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="É necessário informar o produto da venda",
        )

    return [{
        "produto_id": produto_id,
        "variacao_id": payload.get("variacao_id"),
        "quantidade": quantidade,
        "preco_unitario": payload.get("preco_unitario") or 0.0,
    }]


def serializar_venda(venda: Venda):
    itens = [{
        "id": item.id,
        "produto_id": item.produto_id,
        "variacao_id": item.variacao_id,
        "variacao_nome": item.variacao.nome_variacao if item.variacao else "",
        "produto_nome": item.produto.nome if item.produto else "Produto indisponível",
        "quantidade": item.quantidade,
        "preco_unitario": item.preco_unitario,
    } for item in venda.itens]
    total = venda.preco_total if venda.preco_total is not None else venda.valor_total
    pagamentos = venda.pagamentos
    if pagamentos is None:
        pagamentos = ([{"forma_pagamento": venda.forma_pagamento, "valor": total}]
                      if venda.forma_pagamento and total else [])
    cliente = venda.cliente or venda.comprador or "Cliente não informado"
    return {
        "id": venda.id,
        "cliente": cliente,
        "comprador": cliente,
        "produto_id": venda.produto_id,
        "produto_nome": itens[0]["produto_nome"] if itens else "Produto não informado",
        "variacao_id": itens[0]["variacao_id"] if itens else None,
        "quantidade": venda.quantidade or sum(item["quantidade"] for item in itens),
        "valor_total": venda.valor_total,
        "preco_total": total,
        "status": venda.status or "Concluída",
        "forma_pagamento": venda.forma_pagamento or "PIX",
        "pagamentos": pagamentos,
        "associado_id": venda.associado_id,
        "desconto_percentual": venda.desconto_percentual or 0,
        "data_venda": _formatar_data_venda(venda.data_venda),
        "itens": itens,
    }


def listar_vendas(db: Session):
    return [serializar_venda(venda) for venda in db.query(Venda).order_by(Venda.id.desc()).all()]


def _centavos(valor):
    return int((Decimal(str(valor)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _ajustar_estoque(produto: Produto, variacao: VariacaoProduto | None, quantidade: int):
    estoque = produto.estoque if produto.estoque is not None else produto.quantidade or 0
    if estoque + quantidade < 0:
        raise HTTPException(status_code=409, detail=f"Estoque insuficiente para {produto.nome}.")
    if variacao is not None:
        saldo_variacao = (variacao.estoque or 0) + quantidade
        if saldo_variacao < 0:
            raise HTTPException(status_code=409, detail=f"Estoque insuficiente para {variacao.nome_variacao}.")
        variacao.estoque = saldo_variacao
    produto.estoque = estoque + quantidade
    produto.quantidade = produto.estoque


def _repor_estoque(venda: Venda):
    if venda.estoque_baixado:
        for item in venda.itens:
            if item.produto:
                _ajustar_estoque(item.produto, item.variacao, item.quantidade)


def registrar_venda(db: Session, dados, venda: Venda | None = None):
    payload = dados.model_dump() if hasattr(dados, "model_dump") else dict(dados)
    precos_anteriores = {}
    itens_anteriores = {}
    if venda is not None:
        itens_anteriores = {item.id: item for item in venda.itens}
        for item in venda.itens:
            precos_anteriores.setdefault((item.produto_id, item.variacao_id), _centavos(item.preco_unitario))
        _repor_estoque(venda)
    else:
        venda = Venda()

    itens = []
    subtotal = 0
    pagamentos = payload.get("pagamentos")
    for item in _normalizar_itens(payload):
        produto = db.get(Produto, item["produto_id"])
        if not produto or produto.arquivado:
            raise HTTPException(status_code=404, detail="Produto não encontrado no catálogo.")

        variacao_id = item.get("variacao_id")
        variacao = db.get(VariacaoProduto, variacao_id) if variacao_id else None
        if variacao_id and (variacao is None or variacao.produto_id != produto.id):
            raise HTTPException(status_code=422, detail=f"Variação inválida para {produto.nome}.")
        if not variacao and produto.variacoes:
            raise HTTPException(status_code=422, detail=f"Selecione uma variação de {produto.nome}.")

        quantidade = item["quantidade"]
        preco = _centavos(produto.preco) + (_centavos(variacao.preco_adicional or 0) if variacao else 0)
        preco = precos_anteriores.get((produto.id, variacao_id), preco)
        item_anterior = itens_anteriores.get(item.get("id"))
        if item_anterior and (item_anterior.produto_id, item_anterior.variacao_id) == (produto.id, variacao_id):
            preco = _centavos(item_anterior.preco_unitario)
        if pagamentos is None and item.get("preco_unitario"):
            preco = _centavos(item["preco_unitario"])
        _ajustar_estoque(produto, variacao, -quantidade)
        subtotal += preco * quantidade
        itens.append(ItemVenda(produto=produto, variacao=variacao, quantidade=quantidade, preco_unitario=preco / 100))

    associado_id = payload.get("associado_id")
    if associado_id and db.get(Associado, associado_id) is None:
        raise HTTPException(status_code=422, detail="Associado não encontrado.")
    total = int((Decimal(subtotal) * Decimal("0.9")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if associado_id else subtotal
    desconto = subtotal - total
    if pagamentos is not None:
        if sum(_centavos(pagamento["valor"]) for pagamento in pagamentos) != total:
            raise HTTPException(status_code=422, detail=f"Os pagamentos devem somar R$ {total / 100:.2f}.")
        forma_pagamento = " + ".join(p["forma_pagamento"] for p in pagamentos) or payload.get("forma_pagamento") or "PIX"
    else:
        total_informado = payload.get("preco_total") or payload.get("valor_total")
        if total_informado:
            total = _centavos(total_informado)
        forma_pagamento = payload.get("forma_pagamento") or "PIX"

    venda.cliente = venda.comprador = _normalizar_cliente(payload)
    venda.produto_id = itens[0].produto.id
    venda.quantidade = sum(item.quantidade for item in itens)
    venda.itens = itens
    venda.valor_total = venda.preco_total = total / 100
    venda.forma_pagamento = forma_pagamento
    venda.pagamentos = pagamentos
    venda.associado_id = associado_id
    venda.desconto_percentual = 10 if associado_id else 0
    venda.valor_desconto = desconto / 100
    venda.status = payload.get("status") or "Concluída"
    venda.estoque_baixado = True
    db.add(venda)
    db.flush()
    return venda


def buscar_venda(db: Session, venda_id: int):
    venda = db.get(Venda, venda_id)
    if venda is None:
        raise HTTPException(status_code=404, detail="Venda não encontrada.")
    return venda


def excluir_venda(db: Session, venda: Venda):
    _repor_estoque(venda)
    db.delete(venda)
