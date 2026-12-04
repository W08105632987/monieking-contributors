"""KYC gate: customers and officers must finish identity verification (NIN) before they can use the app's services."""
from fastapi import HTTPException

KYC_CODE = "kyc_required"
KYC_MESSAGE = "Please complete your KYC (identity verification) to use this service."


def needs_kyc(user) -> bool:
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    return role in ("customer", "officer") and not (user.nin_linked or user.bvn_linked)


def require_kyc(user) -> None:
    if needs_kyc(user):
        raise HTTPException(status_code=403, detail={"code": KYC_CODE, "message": KYC_MESSAGE})


def require_buyer_kyc(user) -> None:
    """Buying services needs verified identity for everyone, service workers included. (Workers' own job work is not gated by this.)"""
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    if role in ("customer", "officer", "service_worker") and not (user.nin_linked or user.bvn_linked):
        raise HTTPException(status_code=403, detail={"code": KYC_CODE, "message": KYC_MESSAGE})


# Service workers who signed up from this date on must verify their NIN before they can take jobs.
# Workers who joined earlier keep working as before and are only asked (by a banner) to get their wallet.
NEW_WORKER_KYC_FROM = "2026-12-05"


def worker_blocked_until_kyc(user) -> bool:
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    if role != "service_worker" or user.nin_linked or user.bvn_linked or not user.created_at:
        return False
    return user.created_at.date().isoformat() >= NEW_WORKER_KYC_FROM
