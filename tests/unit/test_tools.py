from agent.tools import (
    check_country_restriction,
    check_kyc_status,
    get_account_balance,
    lookup_customer,
)


def test_lookup_customer_known():
    result = lookup_customer("cust_001")
    assert result["name"] == "Amit Shah"
    assert result["kyc_verified"] is True


def test_lookup_customer_unknown_returns_error_not_exception():
    result = lookup_customer("cust_does_not_exist")
    assert result == {"error": "customer not found"}


def test_check_kyc_status_unverified_customer():
    result = check_kyc_status("cust_003")
    assert result == {"customer_id": "cust_003", "kyc_verified": False}


def test_check_kyc_status_unknown_customer():
    assert check_kyc_status("nope") == {"error": "customer not found"}


def test_get_account_balance_known():
    assert get_account_balance("cust_002") == {"customer_id": "cust_002", "balance": 12000}


def test_get_account_balance_unknown_customer():
    assert get_account_balance("nope") == {"error": "customer not found"}


def test_check_country_restriction_restricted():
    assert check_country_restriction("Iran") == {"country": "Iran", "restricted": True}


def test_check_country_restriction_allowed():
    assert check_country_restriction("Canada") == {"country": "Canada", "restricted": False}


def test_check_country_restriction_is_case_insensitive():
    """Was a policy bypass before the fix: 'iran' (any case variant other than
    'Iran') was NOT caught, and destination_country is a free-text form field.
    Fixed by lower-casing both sides of the membership check (mirrors the fix
    in policies/decision.rego)."""
    assert check_country_restriction("iran") == {"country": "iran", "restricted": True}
    assert check_country_restriction("IRAN") == {"country": "IRAN", "restricted": True}
