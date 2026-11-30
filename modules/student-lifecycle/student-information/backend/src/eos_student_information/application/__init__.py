"""Application services and use cases for student-information."""

from __future__ import annotations

from .service import (
    Actor,
    ServiceError,
    attach_document,
    change_status,
    create_person,
    delete_document,
    erase_person,
    get_guardian_consent_history,
    get_person,
    get_status_history,
    issue_id_card,
    list_documents,
    list_id_cards,
    list_people,
    republish_account_links,
    revoke_id_card,
    set_guardian_consent,
    update_person,
)

__all__ = [
    "Actor",
    "ServiceError",
    "attach_document",
    "change_status",
    "create_person",
    "delete_document",
    "erase_person",
    "get_guardian_consent_history",
    "get_person",
    "get_status_history",
    "issue_id_card",
    "list_documents",
    "list_id_cards",
    "list_people",
    "republish_account_links",
    "revoke_id_card",
    "set_guardian_consent",
    "update_person",
]
