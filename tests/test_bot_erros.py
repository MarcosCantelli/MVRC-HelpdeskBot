"""Falhas na API ou no Telegram não derrubam o bot nem vazam detalhes."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.bot import bot


@pytest.mark.parametrize("funcao", [bot.buscar_ticket_por_codigo, bot.buscar_ticket_por_id])
def test_busca_usa_timeout(funcao):
    with patch("app.bot.bot.requests.get") as get:
        funcao("1")

    assert get.call_args.kwargs["timeout"] == bot.HTTP_TIMEOUT


@pytest.mark.parametrize(
    "verbo, funcao, argumentos, mensagem",
    [
        ("patch", bot.alterar_status_ticket, (1, "aberto"), "Erro ao alterar status."),
        ("post", bot.adicionar_observacao_admin, ("obs",), "Erro ao adicionar observação."),
    ],
)
def test_erro_da_api_nao_vaza_detalhes(verbo, funcao, argumentos, mensagem):
    update = MagicMock()
    update.message.reply_text = AsyncMock()
    context = MagicMock()
    context.user_data = {"ticket_atual": {"id": 1, "code": "TK1"}}

    with patch(f"app.bot.bot.requests.{verbo}", side_effect=RuntimeError("segredo")):
        asyncio.run(funcao(update, context, *argumentos))

    update.message.reply_text.assert_awaited_once_with(mensagem)


def test_falha_na_notificacao_nao_registra_o_token(capsys):
    def falha(*args, **kwargs):
        raise RuntimeError("https://api.telegram.org/botSEGREDO/sendMessage")

    assert bot.notificar_cliente_fechamento({"chat_id": "7"}, request_func=falha) is None
    assert "SEGREDO" not in capsys.readouterr().out
