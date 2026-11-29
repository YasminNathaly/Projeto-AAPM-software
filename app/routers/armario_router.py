from sqlite3 import SQLITE_CONSTRAINT_UNIQUE
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.controllers import armario_controller
from app.database import get_db
from app.models.usuario import Usuario
from app.routers.auth_router import get_usuario_atual

router = APIRouter()


class VitrineDados(BaseModel):
    numero: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    localizacao: str | None = None
    status: Literal["Disponível", "Ocupado", "Manutenção"] = "Disponível"
    nome_completo: str | None = None


class VitrinePublica(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    localizacao: str | None
    status: str | None


class VitrineAdministrativa(VitrinePublica):
    nome_completo: str | None


def exigir_usuario_ativo(usuario: Usuario = Depends(get_usuario_atual)):
    if not usuario.ativo:
        raise HTTPException(status_code=403, detail="Usuário inativo.")


def gravar_vitrine(db, operacao, *args):
    try:
        return operacao(db, *args)
    except IntegrityError as erro:
        db.rollback()
        if getattr(erro.orig, "sqlite_errorcode", None) == SQLITE_CONSTRAINT_UNIQUE:
            raise HTTPException(status_code=409, detail="Já existe uma vitrine com esse número.") from erro
        raise


@router.get("", response_model=list[VitrinePublica])
def listar(db: Session = Depends(get_db)):
    return armario_controller.listar(db)


@router.get("/admin", response_model=list[VitrineAdministrativa], dependencies=[Depends(exigir_usuario_ativo)])
def listar_admin(db: Session = Depends(get_db)):
    return armario_controller.listar(db)


@router.post(
    "", response_model=VitrineAdministrativa, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_usuario_ativo)],
)
def criar(vitrine: VitrineDados, db: Session = Depends(get_db)):
    return gravar_vitrine(db, armario_controller.criar, vitrine)


@router.post(
    "/lote", response_model=list[VitrineAdministrativa], status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_usuario_ativo)],
)
def criar_lote(vitrines: Annotated[list[VitrineDados], Field(min_length=1)], db: Session = Depends(get_db)):
    return gravar_vitrine(db, armario_controller.criar_lote, vitrines)


@router.put("/{armario_id}", response_model=VitrineAdministrativa, dependencies=[Depends(exigir_usuario_ativo)])
def atualizar(armario_id: int, vitrine: VitrineDados, db: Session = Depends(get_db)):
    res = gravar_vitrine(db, armario_controller.atualizar, armario_id, vitrine)
    if not res:
        raise HTTPException(status_code=404, detail="Vitrine não encontrada.")
    return res


@router.delete(
    "/{armario_id}", status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(exigir_usuario_ativo)],
)
def deletar(armario_id: int, db: Session = Depends(get_db)):
    sucesso = armario_controller.deletar(db, armario_id)
    if not sucesso:
        raise HTTPException(status_code=404, detail="Vitrine não encontrada.")
    return None
