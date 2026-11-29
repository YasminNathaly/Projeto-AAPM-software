import importlib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import database
from app.auth_utils import hash_senha
from app.models.armario import Armario
from app.models.usuario import Usuario


class VitrinesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        cls.addClassCleanup(engine.dispose)
        cls.session = sessionmaker(bind=engine)
        cls.enterClassContext(patch.object(database, "engine", engine))
        cls.enterClassContext(patch.object(database, "SessionLocal", cls.session))
        cls.app = importlib.import_module("main").app
        database.Base.metadata.create_all(engine)
        with cls.session.begin() as db:
            db.add(Usuario(
                nome="Equipe de teste",
                email="equipe@example.com",
                senha=hash_senha("SenhaDeTeste123"),
                role="ADMIN",
                ativo=True,
            ))

    def setUp(self):
        with self.session.begin() as db:
            db.query(Armario).delete()
        self.publico = self.enterContext(TestClient(self.app))

    def painel(self):
        client = self.enterContext(TestClient(self.app))
        login = client.post("/api/auth/login", json={
            "email": "equipe@example.com",
            "senha": "SenhaDeTeste123",
        })
        self.assertEqual(login.status_code, 200, login.text)
        return client

    def test_paginas_e_acessos(self):
        self.assertIn("/api/vitrines", self.publico.get("/").text)
        redirect = self.publico.get("/admin", follow_redirects=False)
        self.assertEqual(redirect.status_code, 302)
        self.assertEqual(redirect.headers["location"], "/login")

        painel = self.painel()
        response = painel.get("/admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn(">Vitrines<", response.text)
        self.assertIn("Cadastrar vitrine", response.text)
        self.assertNotIn(">Armários<", response.text)
        script = painel.get("/static/js/script.js").text
        self.assertIn("armario: '/api/vitrines'", script)
        self.assertIn("apiFetch(API_URLS.armario + '/admin')", script)

        for endpoint in ("/api/vitrines", "/api/armarios"):
            self.assertEqual(self.publico.get(endpoint + "/admin").status_code, 401)
            self.assertEqual(self.publico.post(endpoint, json={"numero": "001"}).status_code, 401)
            self.assertEqual(self.publico.put(endpoint + "/1", json={"numero": "001"}).status_code, 401)
            self.assertEqual(self.publico.delete(endpoint + "/1").status_code, 401)

    def test_cadastro_edicao_exclusao_e_consulta_publica(self):
        painel = self.painel()
        registro = {
            "numero": " 001 ",
            "localizacao": "Bloco A",
            "status": "Ocupado",
            "nome_completo": "Pessoa de teste",
        }
        resposta = painel.post("/api/vitrines", json=registro)
        self.assertEqual(resposta.status_code, 201, resposta.text)
        vitrine = resposta.json()
        self.assertEqual(vitrine["numero"], "001")
        self.assertEqual(painel.get("/api/vitrines/admin").json(), [vitrine])
        publico = {key: value for key, value in vitrine.items() if key != "nome_completo"}
        self.assertEqual(self.publico.get("/api/vitrines").json(), [publico])
        self.assertEqual(self.publico.get("/api/armarios/").json(), [publico])

        endpoint = f"/api/vitrines/{vitrine['id']}"
        editado = painel.put(endpoint, json={
            "numero": "001", "localizacao": "Bloco B", "status": "Disponível",
        })
        self.assertEqual(editado.status_code, 200, editado.text)
        self.assertIsNone(editado.json()["nome_completo"])
        self.assertEqual(self.publico.get("/api/vitrines").json()[0]["status"], "Disponível")
        self.assertEqual(self.publico.get("/api/vitrines").json()[0]["localizacao"], "Bloco B")

        self.assertEqual(painel.delete(endpoint).status_code, 204)
        self.assertEqual(self.publico.get("/api/vitrines").json(), [])
        self.assertEqual(painel.delete(endpoint).status_code, 404)
        self.assertEqual(painel.put(endpoint, json={"numero": "001"}).status_code, 404)

    def test_validacao_e_numeros_duplicados(self):
        painel = self.painel()
        endpoint = "/api/vitrines"
        self.assertEqual(painel.post(endpoint, json={"numero": " "}).status_code, 422)
        self.assertEqual(painel.post(endpoint, json={"numero": "003", "status": "Inválido"}).status_code, 422)
        self.assertEqual(painel.post(endpoint, json={"numero": "003"}).status_code, 201)
        segunda = painel.post(endpoint, json={"numero": "004"})
        self.assertEqual(segunda.status_code, 201, segunda.text)
        self.assertEqual(painel.post(endpoint, json={"numero": "003"}).status_code, 409)
        alvo = f"{endpoint}/{segunda.json()['id']}"
        self.assertEqual(painel.put(alvo, json={"numero": "003"}).status_code, 409)
        self.assertEqual(sorted(x["numero"] for x in painel.get(endpoint + "/admin").json()), ["003", "004"])
        self.assertEqual(painel.put(alvo, json={"numero": "005"}).status_code, 200)

    def test_registro_existente_continua_disponivel(self):
        with self.session.begin() as db:
            db.add(Armario(numero="ANTIGA", localizacao="Loja", status="Manutenção"))
        self.assertEqual(self.publico.get("/api/vitrines").json()[0]["numero"], "ANTIGA")
        self.assertEqual(self.painel().get("/api/vitrines/admin").json()[0]["status"], "Manutenção")


if __name__ == "__main__":
    unittest.main()
