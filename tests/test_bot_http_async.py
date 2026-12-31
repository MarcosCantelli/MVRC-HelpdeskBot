"""As chamadas à API feitas por handlers async rodam fora do event loop."""
import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.bot import bot

TICKET = {"id": 1, "code": "TK1", "user": "u", "status": "aberto", "chat_id": "7"}


def _update():
    update = MagicMock()
    update.effective_user.id = 7
    update.effective_user.full_name = "u"
    update.effective_chat.id = 7
    update.message.reply_text = AsyncMock()
    return update


@pytest.mark.parametrize(
    "verbo, funcao, argumentos",
    [
        ("get", bot.consultar_ticket_admin, ("TK1",)),
        ("get", bot.consultar_ticket_usuario, ("TK1",)),
        ("patch", bot.alterar_status_ticket, (1, "aberto")),
        ("post", bot.adicionar_observacao_admin, ("obs",)),
        ("post", bot.adicionar_observacao_usuario, ("obs",)),
    ],
)
def test_chamada_http_nao_bloqueia_o_bot(verbo, funcao, argumentos):
    threads = []

    def fake(*args, **kwargs):
        threads.append(threading.current_thread())
        assert kwargs["timeout"] == bot.HTTP_TIMEOUT
        return MagicMock(status_code=200, json=lambda: dict(TICKET))

    context = MagicMock()
    context.user_data = {"ticket_atual": dict(TICKET), "meu_ticket_atual": dict(TICKET)}

    with patch("app.bot.bot.requests.get", fake), patch(f"app.bot.bot.requests.{verbo}", fake):
        asyncio.run(funcao(_update(), context, *argumentos))

    assert threads
    assert threading.main_thread() not in threads
