from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.controllers import venda_controller
from app.database import get_db
from app.routers.auth_router import get_usuario_atual


# --- Schemas (Pydantic) ---
class ItemVendaInput(BaseModel):
    id: int | None = None
    produto_id: int
    variacao_id: int | None = None
    quantidade: int = Field(default=1, ge=1)
    preco_unitario: float | None = Field(default=0.0, ge=0, allow_inf_nan=False)


class PagamentoInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    forma_pagamento: str = Field(min_length=1)
    valor: float = Field(gt=0, allow_inf_nan=False)


class VendaCreate(BaseModel):
    cliente: Optional[str] = "Cliente Não Informado"
    comprador: Optional[str] = None
    produto_id: Optional[int] = None
    variacao_id: int | None = None
    associado_id: int | None = None
    quantidade: int = Field(default=1, ge=1)
    preco_total: float | None = Field(default=0.0, ge=0, allow_inf_nan=False)
    valor_total: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    forma_pagamento: str = "PIX"
    status: str = "Concluída"
    itens: Optional[List[ItemVendaInput]] = None
    pagamentos: list[PagamentoInput] | None = None


class VendaResponse(BaseModel):
    id: int
    cliente: Optional[str] = "Cliente Não Informado"
    comprador: Optional[str] = "Cliente Não Informado"
    produto_id: Optional[int] = None
    produto_nome: str
    variacao_id: int | None = None
    associado_id: int | None = None
    desconto_percentual: float = 0
    quantidade: int = 1
    preco_total: float = 0.0
    valor_total: Optional[float] = 0.0
    forma_pagamento: str = "PIX"
    status: str = "Concluída"
    data_venda: Optional[str] = None
    pagamentos: list[PagamentoInput]
    itens: List[dict] = []

    model_config = ConfigDict(from_attributes=True)


# --- Router ---
router = APIRouter(prefix="/api/vendas", tags=["Vendas"])

@router.get("", response_model=List[VendaResponse])   # tirei a "/"
def listar_vendas(db: Session = Depends(get_db)):
    return venda_controller.listar_vendas(db)

@router.post("", response_model=VendaResponse, status_code=status.HTTP_201_CREATED)  # tirei a "/"
def registrar_venda(dados: VendaCreate, db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    venda = venda_controller.registrar_venda(db, dados)
    db.commit()
    return venda_controller.serializar_venda(venda)


@router.post("/lote", response_model=list[VendaResponse], status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(get_usuario_atual)])
def registrar_lote(dados: Annotated[list[VendaCreate], Field(min_length=1)], db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    vendas = [venda_controller.registrar_venda(db, registro) for registro in dados]
    db.commit()
    return [venda_controller.serializar_venda(venda) for venda in vendas]


@router.put("/{venda_id}", response_model=VendaResponse, dependencies=[Depends(get_usuario_atual)])
def atualizar(venda_id: int, dados: VendaCreate, db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    venda = venda_controller.buscar_venda(db, venda_id)
    venda_controller.registrar_venda(db, dados, venda)
    db.commit()
    return venda_controller.serializar_venda(venda)


@router.delete("/{venda_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(get_usuario_atual)])
def excluir(venda_id: int, db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    venda_controller.excluir_venda(db, venda_controller.buscar_venda(db, venda_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
