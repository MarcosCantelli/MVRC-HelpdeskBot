from flask import Flask, request, jsonify
from app.database.db import SessionLocal, Base, engine
from app.models.ticket import Ticket
from dotenv import load_dotenv
import os
import logging
from typing import Dict, Any, Tuple
from datetime import datetime, timezone
from sqlalchemy import func

logger = logging.getLogger(__name__)

load_dotenv()

# CSRF não se aplica: a API não usa cookie nem sessão, só lê corpo
# application/json e não libera CORS, então um site de terceiros não consegue
# forjar a chamada pelo navegador.
app = Flask(__name__)  # NOSONAR


def utcnow():
    return datetime.now(timezone.utc)


def normalize_admin_values(value):
    if not value:
        return []

    values = []
    for candidate in value.replace("\n", ",").split(","):
        candidate = candidate.strip().strip('"').strip("'")
        if candidate:
            values.append(candidate)
    return values


def get_admin_ids():
    """
    Mantida em paridade com app/bot/bot.py — precisa reconhecer as MESMAS
    variáveis de ambiente, senão a API rejeita ações de quem o bot considera admin.
    """
    candidates = [
        "ADMIN_IDS",
        "TELEGRAM_ADMIN_ID",
        "TELEGRAM_ADMIN_IDS",
        "ADMIN_CHAT_ID",
        "TELEGRAM_CHAT_ID",
    ]

    ids = []
    for key in candidates:
        ids.extend(normalize_admin_values(os.getenv(key, "")))

    return list(dict.fromkeys(ids))


ADMIN_IDS = get_admin_ids()


# ==============================
# INIT DB
# ==============================
def init_db():
    try:
        logger.info("Inicializando banco de dados")

        from app.models.ticket import Ticket

        Base.metadata.create_all(bind=engine)

        logger.info("Banco inicializado com sucesso")

    except Exception:
        logger.exception("Erro ao inicializar banco de dados")
        raise


# ==============================
# GERAR CÓDIGO
# ==============================
def gerar_ticket_code(db, category):
    ano = datetime.now(timezone.utc).year

    total = db.query(func.count(Ticket.id)).scalar() or 0
    numero = str(total + 1).zfill(3)

    return f"TK{ano}{numero}"


# ==============================
# CREATE
# ==============================
def create_ticket_service(data: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    if not data or not data.get("user") or not data.get("description"):
        return {"error": "Campos obrigatórios"}, 400

    init_db()
    db = SessionLocal()

    try:
        ticket_code = gerar_ticket_code(db, data.get("category"))

        ticket = Ticket(
            ticket_code=ticket_code,
            user=data["user"],
            category=data.get("category"),
            subcategory=data.get("subcategory"),
            description=data["description"],
            ai_suggestion=data.get("ai_suggestion"),
            status="aberto",
            chat_id=data.get("chat_id")
        )

        db.add(ticket)
        db.commit()
        db.refresh(ticket)

        return {
            "id": ticket.id,
            "ticket_code": ticket.ticket_code,
            "status": ticket.status,
            "created_at": ticket.created_at
        }, 201

    except Exception:
        db.rollback()
        logger.exception("Erro ao criar ticket")
        return {"error": "erro interno"}, 500

    finally:
        db.close()


# ==============================
# BUSCAR TICKET POR CÓDIGO
# ==============================
@app.route("/ticket/<ticket_code>", methods=["GET"])
def get_ticket_by_code(ticket_code):
    db = SessionLocal()

    try:
        ticket = db.query(Ticket).filter(Ticket.ticket_code == ticket_code).first()

        if not ticket:
            return {"error": "not found"}, 404

        return {
            "id": ticket.id,
            "code": ticket.ticket_code,
            "user": ticket.user,
            "category": ticket.category,
            "subcategory": ticket.subcategory,
            "description": ticket.description,
            "ai_suggestion": ticket.ai_suggestion,
            "status": ticket.status,
            "created_at": ticket.created_at,
            "closed_at": ticket.closed_at,
            "chat_id": ticket.chat_id,
            "admin_notes": ticket.admin_notes
        }, 200

    except Exception:
        logger.exception("Erro ao buscar ticket")
        return {"error": "erro interno"}, 500

    finally:
        db.close()


# ==============================
# LISTAR TICKETS
# ==============================
@app.route("/tickets", methods=["GET"])
def list_tickets():
    db = None

    try:
        init_db()
        db = SessionLocal()
        tickets = db.query(Ticket).all()

        return jsonify([
            {
                "id": t.id,
                "code": t.ticket_code,
                "user": t.user,
                "status": t.status,
                "created_at": t.created_at,
                "closed_at": t.closed_at,
                "chat_id": t.chat_id,
            } for t in tickets
        ]), 200

    except Exception:
        logger.exception("Erro ao listar tickets")
        return {"error": "erro interno"}, 500

    finally:
        if db:
            db.close()


# ==============================
# FECHAR TICKET
# ==============================
@app.route("/ticket/<int:ticket_id>/close", methods=["POST"])
def close_ticket(ticket_id):
    data = request.get_json() or {}
    admin_id = str(data.get("admin"))

    if admin_id not in ADMIN_IDS:
        logger.warning("Tentativa de close negada para admin_id=%r", admin_id)
        return {"error": "não autorizado"}, 403

    db = SessionLocal()

    try:
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()

        if not ticket:
            return {"error": "not found"}, 404

        ticket.status = "encerrado"
        ticket.closed_at = utcnow()
        ticket.closed_by = admin_id
        if data.get("notes"):
            ticket.admin_notes = data.get("notes")

        db.commit()

        return {"status": "encerrado"}, 200

    except Exception:
        db.rollback()
        logger.exception("Erro ao fechar ticket")
        return {"error": "erro interno"}, 500

    finally:
        db.close()


# ==============================
# ALTERAR STATUS TICKET
# ==============================
@app.route("/ticket/<int:ticket_id>/status", methods=["PATCH"])
def update_ticket_status(ticket_id):
    data = request.get_json() or {}
    admin_id = str(data.get("admin"))

    if admin_id not in ADMIN_IDS:
        logger.warning("Tentativa de status negada para admin_id=%r", admin_id)
        return {"error": "não autorizado"}, 403

    db = SessionLocal()

    try:
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()

        if not ticket:
            return {"error": "not found"}, 404

        new_status = data.get("status")
        if new_status not in ["aberto", "em atendimento", "encerrado"]:
            return {"error": "status inválido"}, 400

        ticket.status = new_status
        if new_status == "encerrado":
            ticket.closed_at = utcnow()
            ticket.closed_by = admin_id

        db.commit()

        return {"status": new_status}, 200

    except Exception:
        db.rollback()
        logger.exception("Erro ao alterar status")
        return {"error": "erro interno"}, 500

    finally:
        db.close()


# ==============================
# ADICIONAR OBSERVAÇÃO
# ==============================
@app.route("/ticket/<int:ticket_id>/note", methods=["POST"])
def add_ticket_note(ticket_id):
    data = request.get_json() or {}
    admin_id = str(data.get("admin"))
    note = data.get("note")

    is_admin = admin_id in ADMIN_IDS
    chat_id = str(data.get("chat_id") or "")

    if not is_admin and not chat_id:
        logger.warning("Tentativa de nota sem identificação")
        return {"error": "não autorizado"}, 403

    if not note:
        return {"error": "observação obrigatória"}, 400

    db = SessionLocal()

    try:
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()

        if not ticket:
            return {"error": "not found"}, 404

        # Quem não é admin só comenta no próprio chamado.
        if not is_admin and chat_id != str(ticket.chat_id):
            logger.warning("Tentativa de nota em chamado de outra pessoa")
            return {"error": "não autorizado"}, 403

        existing_notes = ticket.admin_notes or ""
        if existing_notes:
            existing_notes += "\n"
        ticket.admin_notes = existing_notes + f"{utcnow()}: {note}"

        db.commit()

        return {"message": "observação adicionada"}, 200

    except Exception:
        db.rollback()
        logger.exception("Erro ao adicionar observação")
        return {"error": "erro interno"}, 500

    finally:
        db.close()


# ==============================
# CREATE ROUTE
# ==============================
@app.route("/ticket", methods=["POST"])
def create_ticket():
    data = request.get_json(silent=True)
    response, status = create_ticket_service(data)
    return jsonify(response), status


@app.route("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    init_db()

    app.run(
        # Só a própria máquina, por padrão. No container, o Dockerfile.api
        # define API_HOST para o bot e a porta publicada alcançarem a API.
        host=os.getenv("API_HOST", "127.0.0.1"),
        port=5000,
        debug=False
    )