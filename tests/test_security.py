import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.app import app
from app.bot import bot


def _criar(client, chat_id):
    resposta = client.post("/ticket", json={"user": "u", "description": "d", "chat_id": chat_id})
    return resposta.get_json()["id"]


def test_dono_do_chamado_adiciona_observacao():
    client = app.test_client()
    ticket_id = _criar(client, "555")

    resposta = client.post(f"/ticket/{ticket_id}/note", json={"chat_id": "555", "note": "ainda falha"})

    assert resposta.status_code == 200


def test_outra_pessoa_nao_adiciona_observacao():
    client = app.test_client()
    ticket_id = _criar(client, "555")

    resposta = client.post(f"/ticket/{ticket_id}/note", json={"chat_id": "999", "note": "x"})

    assert resposta.status_code == 403


def test_observacao_sem_identificacao_e_negada():
    client = app.test_client()

    assert client.post("/ticket/1/note", json={"note": "x"}).status_code == 403


def test_chamadas_ao_api_tem_timeout():
    with patch("app.bot.bot.requests.get") as get:
        bot.listar_tickets()

    assert get.call_args.kwargs["timeout"] == bot.HTTP_TIMEOUT


def test_debug_nao_expoe_lista_de_admins(monkeypatch):
    monkeypatch.setenv("ADMIN_IDS", "424242")
    aplicacao = bot.run_bot("1:token-de-teste")
    handler = next(
        h for h in aplicacao.handlers[0] if "debug" in getattr(h, "commands", ())
    )
    update = MagicMock()
    update.effective_user.id = 7
    update.message.reply_text = AsyncMock()

    asyncio.run(handler.callback(update, MagicMock()))

    texto = update.message.reply_text.call_args.args[0]
    assert "7" in texto
    assert "424242" not in texto


def test_erro_interno_nao_vaza_detalhes():
    update = MagicMock()
    update.message.reply_text = AsyncMock()

    with patch("app.bot.bot.criar_payload", side_effect=RuntimeError("segredo")):
        asyncio.run(bot.criar_ticket(update, "u", {"chat_id": "1"}))

    assert "segredo" not in update.message.reply_text.call_args.args[0]
