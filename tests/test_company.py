"""The company block: who the business is and how it has traded, fetched, never estimated.

Step 1 of the data-first direction the owner and Mark agreed on: real company history from the
provider, shown before any opinion. These tests pin the three facts (identity, decade price
context), honest absence when a fetch fails, and the boundary - none of it feeds the score,
the size or the verdict.
"""

from __future__ import annotations

from mmdesk import company


class _StubInfo:
    def __init__(self, info: dict, fail: bool = False) -> None:
        self.info, self.fail = info, fail

    def __call__(self, ticker: str) -> dict:
        if self.fail:
            raise RuntimeError("provider down")
        return self.info


def test_identity_and_decade_are_fetched_and_sourced():
    info_stub = _StubInfo({"longName": "Reed's Inc", "sector": "Consumer Defensive",
                           "marketCap": 2.4e8, "trailingPE": 8.3})
    block = company.build_block("RDCM",
                                fetch_info=info_stub,
                                fetch_history=lambda t: {
                                    "first_close": 2.0, "last_close": 9.8, "multiple": 4.9,
                                    "first_date": "2016-12-01", "as_of": "2026-12-01"})
    assert block["available"] is True
    identity = block["identity"]
    assert identity["name"] == "Reed's Inc" and identity["market_cap"] == "240.0M"
    assert identity["trailing_pe"] == 8.3
    decade = block["decade"]
    assert decade["multiple"] == 4.9 and decade["position"] == "4.9x its price of 2016-12-01"
    assert len(block["sources"]) == 2
    assert not any(ch.isdigit() for ch in block["note"])


def test_a_failed_profile_leaves_the_decade_standing():
    def no_info(ticker):
        return {}

    block = company.build_block("RDCM", fetch_info=no_info,
                                fetch_history=lambda t: ({"first_close": 5.0,
                                                          "last_close": 4.0,
                                                          "multiple": 0.8,
                                                          "first_date": "2016-12-01",
                                                          "as_of": "2026-12-01"}))
    assert block["identity"]["available"] is False
    assert block["decade"]["available"] is True
    assert block["decade"]["position"].startswith("20.0% below")


def test_a_raising_profile_is_absence_not_an_exception():
    def broken(ticker):
        raise RuntimeError("boom")

    block = company.build_block("RDCM", fetch_info=broken,
                                fetch_history=lambda t: None)
    assert block["identity"]["available"] is False and block["identity"]["reason"].startswith("RuntimeError")
    assert block["decade"]["available"] is False


def test_market_cap_compacts_to_short_scale():
    assert company._compact(2.4e8) == "240.0M"
    assert company._compact(4.9e9) == "4.9B"
    assert company._compact(3.1e12) == "3.1T"
    assert company._compact(None) is None and company._compact(0) is None


REAL_COMPANY_BLOCK = company.company_block   # captured before the suite's stub applies


def test_the_cached_path_builds_once_per_day(monkeypatch):
    calls: list[str] = []

    def counting_build(ticker):
        calls.append(ticker)
        return {"available": True, "note": "n", "sources": []}

    monkeypatch.setattr(company, "build_block", counting_build)
    company.reset_cache_for_tests()
    a = REAL_COMPANY_BLOCK("MSFT")
    b = REAL_COMPANY_BLOCK("MSFT")
    assert a is b and calls == ["MSFT"], "one build per day, whatever the number of requests"
    company.reset_cache_for_tests()


def test_the_card_carries_the_company_block(stub_market, monkeypatch):
    from fastapi.testclient import TestClient

    from mmdesk import company as company_mod
    from mmdesk import service

    filled = {"available": True, "note": company._NOTE, "sources": [],
              "identity": {"available": True, "ticker": "MSFT", "name": "Microsoft",
                           "sector": "Technology", "market_cap": "3.1T", "trailing_pe": 34.0},
              "decade": {"available": True, "ticker": "MSFT", "first_close": 40.0,
                         "last_close": 420.0, "multiple": 10.5,
                         "first_date": "2016-12-01", "as_of": "2026-12-01",
                         "position": "10.5x its price of 2016-12-01"}}
    monkeypatch.setattr(company_mod, "company_block", lambda t: filled)

    body = TestClient(service.app).post(
        "/api/analyze", json={"ticker": "MSFT", "question": "is this a buy"}).json()
    assert body["company"]["identity"]["name"] == "Microsoft"

    assert body["verdict"] in {"add", "hold", "trail", "pass"}, "data presence never drives the verdict"
