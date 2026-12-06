from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
import re
from typing import Any


@dataclass(frozen=True)
class CaseInfo:
    case_number: int
    name: str
    runs: tuple[str, ...]
    symbols: tuple[str, ...]
    permatickers: tuple[int, ...]
    endpoints: tuple[tuple[str, str], ...]
    description: str


CASE_SPLIT_REPLAY = CaseInfo(
    case_number=1,
    name="CASE_SPLIT_REPLAY",
    runs=("R1",),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "actions"), ("sharadar", "stocks")),
    description="Split 2:1 ở R1 (2026-11-06), phát lại các phiên trong cửa sổ với giá đã chia; raw có bản mới, std không đổi (I6).",
)

CASE_SPLIT_DELAYED_APPLICATION = CaseInfo(
    case_number=2,
    name="CASE_SPLIT_DELAYED_APPLICATION",
    runs=("R1", "R2"),
    symbols=("FXB",),
    permatickers=(900002,),
    endpoints=(("sharadar", "actions"), ("sharadar", "stocks")),
    description="Split 2:1 công bố ở R1 (2026-11-09) nhưng stocks áp trễ 2 phiên (tới R2 mới nạp giá đã chia); raw có bản mới ở R2, std không đổi.",
)

CASE_TICKER_RENAME_DELIVERED = CaseInfo(
    case_number=3,
    name="CASE_TICKER_RENAME_DELIVERED",
    runs=("R2",),
    symbols=("FXC", "FXC_NEW"),
    permatickers=(900003,),
    endpoints=(("sharadar", "tickers"), ("sharadar", "stocks"), ("sharadar", "actions")),
    description="FXC đổi mã thành FXC_NEW ở R2 kèm cặp action tickerchangefrom/to, stocks giao dưới mã mới; 1 permaticker, 1 security_id, đủ lịch sử không nhân đôi (I5).",
)

CASE_TICKER_RENAME_IRLA = CaseInfo(
    case_number=4,
    name="CASE_TICKER_RENAME_IRLA",
    runs=("R2",),
    symbols=("FXD", "FXD_NEW"),
    permatickers=(900004,),
    endpoints=(("sharadar", "tickers"), ("sharadar", "stocks"), ("sharadar", "actions")),
    description="Ca IRLA (I5): tickers đổi mã FXD thành FXD_NEW ở R2 kèm cặp action tickerchangefrom/to, nhưng stocks ở R2 vẫn giao mã cũ FXD; tra mã theo lịch sử tickers vẫn khớp.",
)

CASE_VOLUME_REVISION_RECENT = CaseInfo(
    case_number=5,
    name="CASE_VOLUME_REVISION_RECENT",
    runs=("R1",),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "stocks"),),
    description="Sửa volume của phiên cuối 2026-11-06 ở lượt kế R1; raw và std có phiên bản mới, known_from = R1, mart cập nhật.",
)

CASE_VOLUME_REVISION_OLD_REFUSED = CaseInfo(
    case_number=6,
    name="CASE_VOLUME_REVISION_OLD_REFUSED",
    runs=("R3",),
    symbols=("FXH",),
    permatickers=(900008,),
    endpoints=(("sharadar", "stocks"),),
    description="Sửa volume phiên cũ 2026-09-15 ở R3 (cũ hơn R_prev - 10 = 2026-11-02); raw D1 từ chối và đếm 1 rows_refused (I4).",
)

CASE_SPLIT_PRECISION_OLD_REFUSED = CaseInfo(
    case_number=7,
    name="CASE_SPLIT_PRECISION_OLD_REFUSED",
    runs=("R3",),
    symbols=("FXH",),
    permatickers=(900008,),
    endpoints=(("sharadar", "actions"),),
    description="Đổi độ chính xác của split cũ 2020-05-15 thành 2.000000 ở R3; ngoài cửa sổ nên bị bỏ và đếm rows_refused (I4).",
)

CASE_FUNDAMENTAL_RESTATED_FILING = CaseInfo(
    case_number=8,
    name="CASE_FUNDAMENTAL_RESTATED_FILING",
    runs=("R2",),
    symbols=("FXE",),
    permatickers=(900005,),
    endpoints=(("sharadar", "fundamentals"),),
    description="Lần nộp mới 2026-11-10 cho kỳ 2026-09-30 ở R2; phiên bản mới trong raw và std, as-of đổi từ ngày nộp mới.",
)

CASE_FUNDAMENTAL_SPLIT_REPLAY = CaseInfo(
    case_number=9,
    name="CASE_FUNDAMENTAL_SPLIT_REPLAY",
    runs=("R0", "R1"),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "fundamentals"),),
    description="Hồ sơ nộp trước split ở R0, giao lại ở R1 với EPS và số cổ phiếu đã chia; quy nền thô cho cùng giá trị, không sinh bản std (I6).",
)

CASE_FUNDAMENTAL_POST_SPLIT_D7_W = CaseInfo(
    case_number=10,
    name="CASE_FUNDAMENTAL_POST_SPLIT_D7_W",
    runs=("R2",),
    symbols=("FXB",),
    permatickers=(900002,),
    endpoints=(("sharadar", "fundamentals"),),
    description="Hồ sơ nộp sau split ở R2 (2026-11-10), kỳ kết thúc 2026-09-30 trước split 2026-10-20; D7 quy qua mốc neo w khớp số tính tay.",
)

CASE_DIVIDEND_POST_SPLIT_D7 = CaseInfo(
    case_number=11,
    name="CASE_DIVIDEND_POST_SPLIT_D7",
    runs=("R2",),
    symbols=("FXB",),
    permatickers=(900002,),
    endpoints=(("sharadar", "actions"),),
    description="Cổ tức ngày không hưởng quyền 2026-11-10 sau split 2:1 ở R2; cổ tức nền thô khớp số tính tay (0.50 USD).",
)

CASE_CALENDAR_GAP_TEN_DAYS = CaseInfo(
    case_number=12,
    name="CASE_CALENDAR_GAP_TEN_DAYS",
    runs=("R2", "R3"),
    symbols=("FXA", "FXB", "FXC_NEW", "FXD", "FXE", "FXF", "FXH"),
    permatickers=(900001, 900002, 900003, 900004, 900005, 900006, 900008),
    endpoints=(("sharadar", "stocks"),),
    description="R3 (2026-11-22) cách R2 (2026-11-12) đúng 10 ngày lịch; R3 nhận trọn 6 phiên giao dịch trong khoảng nghỉ.",
)

CASE_SPLIT_ANCIENT_SURVIVES = CaseInfo(
    case_number=13,
    name="CASE_SPLIT_ANCIENT_SURVIVES",
    runs=("R4",),
    symbols=("FXH",),
    permatickers=(900008,),
    endpoints=(("sharadar", "actions"),),
    description="Split giao ở R0 từ 2020-05-15 (cũ hơn mọi cửa sổ) vẫn hiện hành ở raw tại R4 và tham gia tính hệ số nền thô.",
)

CASE_OLD_DATE_NEW_KEY_REFUSED = CaseInfo(
    case_number=14,
    name="CASE_OLD_DATE_NEW_KEY_REFUSED",
    runs=("R4",),
    symbols=("FXH",),
    permatickers=(900008,),
    endpoints=(("sharadar", "stocks"),),
    description="Dòng ngày cũ 2026-08-20 lần đầu xuất hiện ở R4; ngoài cửa sổ R_prev - 10 nên bị D1 từ chối và đếm rows_refused (I4).",
)

CASE_DELISTED_OVER_TEN_YEARS_KEPT = CaseInfo(
    case_number=15,
    name="CASE_DELISTED_OVER_TEN_YEARS_KEPT",
    runs=("R4",),
    symbols=("FXG",),
    permatickers=(900007,),
    endpoints=(("sharadar", "tickers"),),
    description="FXG có lastpricedate là 2016-11-15; theo luật theo ngày, FXG hết tư cách ứng viên sau lastpricedate + 10 năm (từ 2026-11-16), các ngày trước đó giữ nguyên.",
)

CASE_WEEKEND_HOLIDAY_D7_SESSION = CaseInfo(
    case_number=16,
    name="CASE_WEEKEND_HOLIDAY_D7_SESSION",
    runs=("R0",),
    symbols=("FXE",),
    permatickers=(900005,),
    endpoints=(("sharadar", "fundamentals"), ("sharadar", "actions")),
    description="Kỳ kết thúc Chủ Nhật 2026-08-30 (lấy phiên 2026-08-28); cổ tức ex-date thứ Ba 2026-09-08 sau lễ (lấy 2026-09-04); hệ số không null.",
)

CASE_RECOMPUTE_SATURDAY_SUSPENDED = CaseInfo(
    case_number=17,
    name="CASE_RECOMPUTE_SATURDAY_SUSPENDED",
    runs=("R3",),
    symbols=("FXF",),
    permatickers=(900006,),
    endpoints=(("sharadar", "stocks"),),
    description="recompute_from - 1 là thứ Bảy 2026-10-31; FXF tạm ngừng giao dịch phiên 2026-10-30; G, Gs nối từ 2026-10-29 đúng (I2).",
)

CASE_ACQUISITION_DUAL_CONTRANAME = CaseInfo(
    case_number=18,
    name="CASE_ACQUISITION_DUAL_CONTRANAME",
    runs=("R0",),
    symbols=("FXG",),
    permatickers=(900007,),
    endpoints=(("sharadar", "actions"),),
    description="Thương vụ mua lại FXG có 2 bên mua cùng ngày 2016-11-15 khác contraname; nạp thành 2 dòng raw riêng, không lỗi khoá.",
)

CASE_CORRECTION_BACKFILL = CaseInfo(
    case_number=19,
    name="CASE_CORRECTION_BACKFILL",
    runs=("R4",),
    symbols=("FXH",),
    permatickers=(900008,),
    endpoints=(("sharadar", "stocks"),),
    description="Landing cũ mang mode=correction được raw áp như lượt giao thường (spec 2026-11-03 §4.1), trên namespace riêng; kho fixture không đổi.",
)

CASE_RAW_CRASH_BEFORE_LOG = CaseInfo(
    case_number=20,
    name="CASE_RAW_CRASH_BEFORE_LOG",
    runs=("R5",),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "stocks"),),
    description="Mô phỏng job raw chết sau ghi dữ liệu, trước ghi raw_load_log ở R5, ý định còn mở; chạy lại rollback theo ý định rồi áp lại, kết quả như chạy 1 lần.",
)

CASE_CLASHING_KEYS_IN_RUN = CaseInfo(
    case_number=21,
    name="CASE_CLASHING_KEYS_IN_RUN",
    runs=("R5b",),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "stocks"),),
    description="Lượt phụ R5b chứa 2 dòng trùng khoá nhưng khác nội dung; job raw ném ContractViolation, ý định còn mở; lượt kế tiếp trên landing đúng phục hồi nội dung cũ.",
)

CASE_RERUN_LATEST_VS_OLD = CaseInfo(
    case_number=22,
    name="CASE_RERUN_LATEST_VS_OLD",
    runs=("R5", "R3"),
    symbols=("FXA",),
    permatickers=(900001,),
    endpoints=(("sharadar", "stocks"),),
    description="Chạy lại R5 và R3 đều thành công, bảng y hệt (I1, raw idempotent theo spec 2026-11-03 §4.1).",
)

CASE_SPAC_DESPAC_NANO = CaseInfo(
    case_number=23,
    name="CASE_SPAC_DESPAC_NANO",
    runs=("R0", "R2"),
    symbols=("NANO",),
    permatickers=(900009,),
    endpoints=(("sharadar", "tickers"), ("sharadar", "stocks")),
    description="NANO có siccode 6770 ở R0, đổi 3559 ở R2; standardize giữ đủ giá từ R0; membership chỉ có từ R2; field cửa sổ đầu tiên không null.",
)

CASE_BENCHMARK_SPY = CaseInfo(
    case_number=24,
    name="CASE_BENCHMARK_SPY",
    runs=("R0",),
    symbols=("SPY",),
    permatickers=(118691,),
    endpoints=(("sharadar", "funds"),),
    description="SPY trong sharadar.funds từ R0 làm benchmark; không nằm trong allow_missing.",
)

ALL_CASES: list[CaseInfo] = [
    CASE_SPLIT_REPLAY,
    CASE_SPLIT_DELAYED_APPLICATION,
    CASE_TICKER_RENAME_DELIVERED,
    CASE_TICKER_RENAME_IRLA,
    CASE_VOLUME_REVISION_RECENT,
    CASE_VOLUME_REVISION_OLD_REFUSED,
    CASE_SPLIT_PRECISION_OLD_REFUSED,
    CASE_FUNDAMENTAL_RESTATED_FILING,
    CASE_FUNDAMENTAL_SPLIT_REPLAY,
    CASE_FUNDAMENTAL_POST_SPLIT_D7_W,
    CASE_DIVIDEND_POST_SPLIT_D7,
    CASE_CALENDAR_GAP_TEN_DAYS,
    CASE_SPLIT_ANCIENT_SURVIVES,
    CASE_OLD_DATE_NEW_KEY_REFUSED,
    CASE_DELISTED_OVER_TEN_YEARS_KEPT,
    CASE_WEEKEND_HOLIDAY_D7_SESSION,
    CASE_RECOMPUTE_SATURDAY_SUSPENDED,
    CASE_ACQUISITION_DUAL_CONTRANAME,
    CASE_CORRECTION_BACKFILL,
    CASE_RAW_CRASH_BEFORE_LOG,
    CASE_CLASHING_KEYS_IN_RUN,
    CASE_RERUN_LATEST_VS_OLD,
    CASE_SPAC_DESPAC_NANO,
    CASE_BENCHMARK_SPY,
]


HOLIDAYS: set[date] = {
    date(2026, 9, 7),
    date(2026, 11, 26),
}

def generate_trading_sessions(start_d: date, end_d: date) -> list[date]:
    cur = start_d
    sessions: list[date] = []
    while cur <= end_d:
        if cur.weekday() < 5 and cur not in HOLIDAYS:
            sessions.append(cur)
        cur += timedelta(days=1)
    return sessions

START_CALENDAR = date(2026, 8, 17)
END_CALENDAR = date(2026, 11, 27)
TRADING_SESSIONS = generate_trading_sessions(START_CALENDAR, END_CALENDAR)

SECURITIES = {
    "FXA": {"permaticker": 900001, "name": "Alpha Corp", "siccode": 7372, "active": True},
    "FXB": {"permaticker": 900002, "name": "Beta Inc", "siccode": 7372, "active": True},
    "FXC": {"permaticker": 900003, "name": "Gamma Ltd", "siccode": 7372, "active": True},
    "FXD": {"permaticker": 900004, "name": "Delta Co", "siccode": 7372, "active": True},
    "FXE": {"permaticker": 900005, "name": "Epsilon Group", "siccode": 7372, "active": True},
    "FXF": {"permaticker": 900006, "name": "Zeta Systems", "siccode": 7372, "active": True},
    "FXG": {"permaticker": 900007, "name": "Eta Holdings", "siccode": 7372, "active": False},
    "FXH": {"permaticker": 900008, "name": "Theta Technologies", "siccode": 7372, "active": True},
    "NANO": {"permaticker": 900009, "name": "Forge Nano", "siccode": 6770, "active": True},
}


@dataclass(frozen=True)
class RunSpec:
    run_date: str
    mode: str
    deliveries: dict[tuple[str, str], list[dict[str, Any]]]
    allow_missing: tuple[str, ...] = ()


ALLOW_MISSING_COMMON: tuple[str, ...] = (
    "sharadar.events",
    "sharadar.holdings_ticker",
    "sharadar.insiders",
    "sharadar.sp500",
)


ALLOW_MISSING_R0: tuple[str, ...] = tuple(e for e in ALLOW_MISSING_COMMON if e != "sharadar.sp500")


def _make_tickers_row(
    ticker: str,
    permaticker: int,
    name: str,
    run_date: str,
    isdelisted: str = "N",
    lastpricedate: str = "2026-11-27",
    siccode: int = 7372,
    table: str = "SEP",
    firstpricedate: str | None = None,
    firstquarter: str = "2016-01-01",
) -> dict[str, Any]:
    if firstpricedate is None:
        firstpricedate = "2015-01-01" if (isdelisted == "Y" or ticker == "FXH" or permaticker == 900008) else "2026-08-17"
    return {
        "table": table,
        "permaticker": permaticker,
        "ticker": ticker,
        "name": name,
        "exchange": "NASDAQ",
        "isdelisted": isdelisted,
        "category": "Domestic Common Stock",
        "cusips": f"99999{permaticker % 1000:03d}1",
        "siccode": siccode,
        "sicsector": "Technology",
        "sicindustry": "Computer Software",
        "figi": f"BBG000{permaticker:06d}",
        "famaindustry": "Software",
        "sector": "Technology",
        "industry": "Application Software",
        "scalemarketcap": "5 - Large",
        "scalerevenue": "5 - Large",
        "relatedtickers": "",
        "currency": "USD",
        "location": "California; U.S.A",
        "lastupdated": run_date,
        "firstadded": "2016-01-01",
        "firstpricedate": firstpricedate,
        "lastpricedate": lastpricedate,
        "firstquarter": firstquarter,
        "lastquarter": "2026Q3",
        "secfilings": "https://www.sec.gov",
        "companysite": f"https://{ticker.lower()}.example.com",
    }


def _make_stocks_row(ticker: str, d: str, open_: float, high: float, low: float, close: float, volume: float, closeadj: float, closeunadj: float, lastupdated: str) -> dict[str, Any]:
    return {
        "ticker": ticker,
        "date": d,
        "open": round(open_, 4),
        "high": round(high, 4),
        "low": round(low, 4),
        "close": round(close, 4),
        "volume": round(volume, 0),
        "closeadj": round(closeadj, 4),
        "closeunadj": round(closeunadj, 4),
        "lastupdated": lastupdated,
    }


def _make_daily_row(ticker: str, d: str, lastupdated: str, mcap: float = 1000000000.0, pe: float = 20.0) -> dict[str, Any]:
    return {
        "ticker": ticker,
        "date": d,
        "lastupdated": lastupdated,
        "ev": round(mcap * 1.05, 2),
        "evebit": 15.0,
        "evebitda": 10.0,
        "marketcap": round(mcap, 2),
        "pb": 2.5,
        "pe": round(pe, 2),
        "ps": 3.0,
    }


def _make_actions_row(d: str, action: str, ticker: str, name: str, value: float | None, contraticker: str = "N/A", contraname: str = "N/A") -> dict[str, Any]:
    return {
        "date": d,
        "action": action,
        "ticker": ticker,
        "name": name,
        "value": value if value is not None else "",
        "contraticker": contraticker or "N/A",
        "contraname": contraname or "N/A",
    }


def _make_sp500_row(d: str, action: str, ticker: str, name: str) -> dict[str, Any]:
    return {
        "date": d,
        "action": action,
        "ticker": ticker,
        "name": name,
        "contraticker": "N/A",
        "contraname": "N/A",
        "note": "",
    }


_FUNDAMENTALS_ALL_COLS = [
    "ticker", "dimension", "calendardate", "date", "reportperiod", "fiscalperiod", "lastupdated", "accoci", "assets", "assetsavg",
    "assetsc", "assetsnc", "assetturnover", "bvps", "capex", "cashneq", "cashnequsd", "cor", "costat", "currentratio", "de", "debt",
    "debtc", "debtnc", "debturnover", "deferredrev", "depamor", "divyield", "dps", "ebit", "ebitda", "ebitdamargin", "ebitdausd",
    "ebitmargin", "ebitusd", "ebt", "eps", "epsdil", "epsusd", "equity", "equityavg", "enterprisevalue", "fcf", "fcfps", "fxdo",
    "gpamargin", "grossmargin", "intangibles", "intext", "invcap", "invcapavg", "inventory", "investments", "investmentsc", "investmentsnc",
    "liabilities", "liabilitiesc", "liabilitiesnc", "marketcap", "ncf", "ncfbus", "ncfcommon", "ncfdebt", "ncfdiv", "ncff", "ncfi",
    "ncfo", "ncfx", "netinc", "netinccmn", "netinccmnusd", "netincdis", "netmargin", "operatingincomemargin", "opinc", "payables",
    "payoutratio", "pb", "pe", "pe1", "prefdivis", "price", "ps", "ps1", "receivables", "retearn", "revenue", "revenueusd", "rnd",
    "roa", "roe", "roic", "ros", "sbcomp", "sgna", "sharefactor", "sharesbas", "shareswa", "shareswadil", "sp500", "tangibleassetvalue",
    "taxassets", "taxexp", "taxliabilities", "tbvps", "totalassets", "workingcapital"
]

_FISCALPERIOD_PATTERN = re.compile(r"^\d{4}-(Q[1-4]|FY)$")


def _make_fundamentals_row(ticker: str, dimension: str, date_: str, reportperiod: str, fiscalperiod: str, eps: float, sharesbas: int, revenue: int, netinc: int, lastupdated: str) -> dict[str, Any]:
    assert _FISCALPERIOD_PATTERN.match(fiscalperiod), (
        f"fiscalperiod phải có dạng 'YYYY-Qn' hoặc 'YYYY-FY', nhưng nhận '{fiscalperiod}' cho ticker {ticker}"
    )
    row: dict[str, Any] = {col: "" for col in _FUNDAMENTALS_ALL_COLS}
    row.update({
        "ticker": ticker,
        "dimension": dimension,
        "calendardate": reportperiod,
        "date": date_,
        "reportperiod": reportperiod,
        "fiscalperiod": fiscalperiod,
        "lastupdated": lastupdated,
        "eps": str(eps),
        "epsdil": str(eps),
        "epsusd": str(eps),
        "sharesbas": str(sharesbas),
        "shareswa": str(sharesbas),
        "shareswadil": str(sharesbas),
        "revenue": str(revenue),
        "revenueusd": str(revenue),
        "netinc": str(netinc),
        "netinccmn": str(netinc),
        "netinccmnusd": str(netinc),
        "assets": str(revenue * 2),
        "totalassets": str(revenue * 2),
        "equity": str(revenue),
        "marketcap": str(sharesbas * 100),
    })
    return row


def _make_alpaca_row(symbol: str, d: str, close: float, volume: float) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "date": d,
        "open": round(close, 4),
        "high": round(close * 1.02, 4),
        "low": round(close * 0.98, 4),
        "close": round(close, 4),
        "volume": round(volume, 0),
        "vwap": round(close * 1.001, 4),
        "trade_count": 5000,
    }


def _make_fred_obs(d: str, realtime_start: str, val: str) -> dict[str, Any]:
    return {
        "date": d,
        "realtime_start": realtime_start,
        "realtime_end": "9999-12-31",
        "value": val,
    }


_SESSIONS_R0 = [s.isoformat() for s in TRADING_SESSIONS if s <= date(2026, 11, 6)]

_r0_tickers = [
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-06"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-06"),
    _make_tickers_row("FXC", 900003, "Gamma Ltd", "2026-11-06"),
    _make_tickers_row("FXD", 900004, "Delta Co", "2026-11-06"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-06"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-06"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-06", isdelisted="Y", lastpricedate="2016-11-15"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-06"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-06", siccode=6770),
    _make_tickers_row("SPY", 118691, "SPDR S&P 500 ETF Trust", "2026-11-06", table="SFP"),
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-06", table="SF1"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-06", table="SF1"),
    _make_tickers_row("FXC", 900003, "Gamma Ltd", "2026-11-06", table="SF1"),
    _make_tickers_row("FXD", 900004, "Delta Co", "2026-11-06", table="SF1"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-06", table="SF1"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-06", table="SF1"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-06", isdelisted="Y", lastpricedate="2016-11-15", table="SF1"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-06", table="SF1"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-06", siccode=6770, table="SF1"),
]

_r0_stocks: list[dict[str, Any]] = []
_r0_daily: list[dict[str, Any]] = []
_r0_alpaca: list[dict[str, Any]] = []

for d in _SESSIONS_R0:
    for sym, info in [("FXA", 900001), ("FXB", 900002), ("FXC", 900003), ("FXD", 900004), ("FXE", 900005), ("FXH", 900008), ("NANO", 900009)]:
        if sym == "FXB":
            if d < "2026-10-20":
                _r0_stocks.append(_make_stocks_row("FXB", d, 50.0, 52.5, 49.5, 50.0, 200000.0, 50.0, 100.0, "2026-11-06"))
                _r0_alpaca.append(_make_alpaca_row("FXB", d, 100.0, 100000.0))
            else:
                _r0_stocks.append(_make_stocks_row("FXB", d, 50.0, 52.5, 49.5, 50.0, 200000.0, 50.0, 50.0, "2026-11-06"))
                _r0_alpaca.append(_make_alpaca_row("FXB", d, 50.0, 200000.0))
        else:
            _r0_stocks.append(_make_stocks_row(sym, d, 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-06"))
            _r0_alpaca.append(_make_alpaca_row(sym, d, 100.0, 100000.0))
        _r0_daily.append(_make_daily_row(sym, d, "2026-11-06"))
    if d != "2026-10-30":
        _r0_stocks.append(_make_stocks_row("FXF", d, 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-06"))
        _r0_daily.append(_make_daily_row("FXF", d, "2026-11-06"))
        _r0_alpaca.append(_make_alpaca_row("FXF", d, 100.0, 100000.0))

_r0_funds = [_make_stocks_row("SPY", d, 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-06") for d in _SESSIONS_R0]

_r0_actions = [
    _make_actions_row("2020-05-15", "split", "FXH", "Theta Technologies", 2.0),
    _make_actions_row("2016-11-15", "acquisitionby", "FXG", "Eta Holdings", None, contraticker="ACQA", contraname="Buyer Alpha LLC"),
    _make_actions_row("2016-11-15", "acquisitionby", "FXG", "Eta Holdings", None, contraticker="ACQA", contraname="Buyer Beta Inc"),
    _make_actions_row("2026-10-20", "split", "FXB", "Beta Inc", 2.0),
    _make_actions_row("2026-09-08", "dividend", "FXE", "Epsilon Group", 0.50),
]

_r0_fundamentals = [
    _make_fundamentals_row("FXA", "ARQ", "2026-10-20", "2026-09-30", "2026-Q3", 4.00, 1000000, 10000000, 4000000, "2026-11-06"),
    _make_fundamentals_row("FXE", "ARQ", "2026-10-15", "2026-09-30", "2026-Q3", 1.00, 1000000, 1000000, 1000000, "2026-11-06"),
    _make_fundamentals_row("FXE", "ARQ", "2026-09-20", "2026-08-30", "2026-Q2", 0.90, 1000000, 900000, 900000, "2026-11-06"),
]

_r0_sp500 = [_make_sp500_row("2026-11-06", "current", "FXA", "Alpha Corp")]

_r0_fred_dff = [_make_fred_obs(d, d, "5.25") for d in _SESSIONS_R0]
_r0_fred_dgs10 = [_make_fred_obs(d, d, "4.15") for d in _SESSIONS_R0]

RUN_R0 = RunSpec(
    run_date="2026-11-06",
    mode="backfill",
    deliveries={
        ("sharadar", "tickers"): _r0_tickers,
        ("sharadar", "stocks"): _r0_stocks,
        ("sharadar", "daily"): _r0_daily,
        ("sharadar", "funds"): _r0_funds,
        ("sharadar", "actions"): _r0_actions,
        ("sharadar", "fundamentals"): _r0_fundamentals,
        ("sharadar", "sp500"): _r0_sp500,
        ("alpaca", "daily_bars"): _r0_alpaca,
        ("fred", "series_observations"): _r0_fred_dff + _r0_fred_dgs10,
    },
    allow_missing=ALLOW_MISSING_R0,
)


_r1_tickers = list(_r0_tickers)

_r1_actions = [
    _make_actions_row("2026-11-06", "split", "FXA", "Alpha Corp", 2.0),
    _make_actions_row("2026-11-09", "split", "FXB", "Beta Inc", 2.0),
]

_r1_stocks: list[dict[str, Any]] = []
_r1_daily: list[dict[str, Any]] = []
_r1_alpaca: list[dict[str, Any]] = []

for sym in ["FXA", "FXB", "FXC", "FXD", "FXE", "FXF", "FXH", "NANO"]:
    close_val = 50.0 if sym in ("FXA", "FXB") else 100.0
    close_unadj = 50.0 if sym in ("FXA", "FXB") else 100.0
    vol = 200000.0 if sym in ("FXA", "FXB") else 100000.0
    _r1_stocks.append(_make_stocks_row(sym, "2026-11-09", close_val, close_val * 1.05, close_val * 0.99, close_val, vol, close_val, close_unadj, "2026-11-09"))
    _r1_daily.append(_make_daily_row(sym, "2026-11-09", "2026-11-09"))
    _r1_alpaca.append(_make_alpaca_row(sym, "2026-11-09", close_val, vol))

_r1_funds = [_make_stocks_row("SPY", "2026-11-09", 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-09")]

_window_r1_sessions = [s.isoformat() for s in TRADING_SESSIONS if date(2026, 10, 27) <= s <= date(2026, 11, 6)]
for d in _window_r1_sessions:
    vol = 240000.0 if d == "2026-11-06" else 200000.0
    close_unadj = 50.0 if d == "2026-11-06" else 100.0
    _r1_stocks.append(_make_stocks_row("FXA", d, 50.0, 52.5, 49.5, 50.0, vol, 50.0, close_unadj, "2026-11-09"))

_r1_fundamentals = [
    _make_fundamentals_row("FXA", "ARQ", "2026-10-20", "2026-09-30", "2026-Q3", 2.00, 2000000, 10000000, 4000000, "2026-11-09"),
]

_r1_fred = [
    _make_fred_obs("2026-11-09", "2026-11-09", "5.25"),
    _make_fred_obs("2026-11-09", "2026-11-09", "4.15"),
]

RUN_R1 = RunSpec(
    run_date="2026-11-09",
    mode="incremental",
    deliveries={
        ("sharadar", "tickers"): _r1_tickers,
        ("sharadar", "stocks"): _r1_stocks,
        ("sharadar", "daily"): _r1_daily,
        ("sharadar", "funds"): _r1_funds,
        ("sharadar", "actions"): _r1_actions,
        ("sharadar", "fundamentals"): _r1_fundamentals,
        ("alpaca", "daily_bars"): _r1_alpaca,
        ("fred", "series_observations"): _r1_fred,
    },
    allow_missing=ALLOW_MISSING_COMMON,
)


_r2_sessions_new = ["2026-11-10", "2026-11-11", "2026-11-12"]

_r2_tickers = [
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-12"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-12"),
    _make_tickers_row("FXC_NEW", 900003, "Gamma Ltd", "2026-11-12"),
    _make_tickers_row("FXD_NEW", 900004, "Delta Co", "2026-11-12"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-12"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-12"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-12", isdelisted="Y", lastpricedate="2016-11-15"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-12"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-12", siccode=3559),
    _make_tickers_row("SPY", 118691, "SPDR S&P 500 ETF Trust", "2026-11-12", table="SFP"),
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-12", table="SF1"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-12", table="SF1"),
    _make_tickers_row("FXC_NEW", 900003, "Gamma Ltd", "2026-11-12", table="SF1"),
    _make_tickers_row("FXD_NEW", 900004, "Delta Co", "2026-11-12", table="SF1"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-12", table="SF1"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-12", table="SF1"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-12", isdelisted="Y", lastpricedate="2016-11-15", table="SF1"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-12", table="SF1"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-12", siccode=3559, table="SF1"),
]

_r2_actions = [
    _make_actions_row("2026-11-10", "dividend", "FXB", "Beta Inc", 0.25),
    _make_actions_row("2026-11-12", "tickerchangefrom", "FXC_NEW", "Gamma Ltd", None, contraticker="FXC"),
    _make_actions_row("2026-11-12", "tickerchangeto", "FXC_NEW", "Gamma Ltd", None, contraticker="FXC_NEW"),
    _make_actions_row("2026-11-12", "tickerchangefrom", "FXD_NEW", "Delta Co", None, contraticker="FXD"),
    _make_actions_row("2026-11-12", "tickerchangeto", "FXD_NEW", "Delta Co", None, contraticker="FXD_NEW"),
]

_r2_stocks: list[dict[str, Any]] = []
_r2_daily: list[dict[str, Any]] = []
_r2_alpaca: list[dict[str, Any]] = []

for d in _r2_sessions_new:
    for sym in ["FXA", "FXB", "FXC_NEW", "FXD", "FXE", "FXF", "FXH", "NANO"]:
        s_ticker = sym
        if sym == "FXB":
            close_val = 25.0
            close_unadj = 25.0
            vol = 400000.0
            alpaca_vol = 400000.0
        elif sym == "FXA":
            close_val = 50.0
            close_unadj = 50.0
            vol = 200000.0
            alpaca_vol = 200000.0
        else:
            close_val = 100.0
            close_unadj = 100.0
            vol = 100000.0
            alpaca_vol = 100000.0
        _r2_stocks.append(_make_stocks_row(s_ticker, d, close_val, close_val * 1.05, close_val * 0.99, close_val, vol, close_val, close_unadj, "2026-11-12"))
        _r2_daily.append(_make_daily_row(s_ticker, d, "2026-11-12"))
        _r2_alpaca.append(_make_alpaca_row(s_ticker, d, close_val, alpaca_vol))

_r2_funds = [_make_stocks_row("SPY", d, 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-12") for d in _r2_sessions_new]

_r2_stocks.append(_make_stocks_row("FXB", "2026-11-05", 25.0, 26.25, 24.75, 25.0, 400000.0, 25.0, 50.0, "2026-11-12"))
_r2_stocks.append(_make_stocks_row("FXB", "2026-11-06", 25.0, 26.25, 24.75, 25.0, 400000.0, 25.0, 50.0, "2026-11-12"))
_r2_stocks.append(_make_stocks_row("FXB", "2026-11-09", 25.0, 26.25, 24.75, 25.0, 400000.0, 25.0, 25.0, "2026-11-12"))

for d in ["2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09"]:
    _r2_stocks.append(_make_stocks_row("FXC_NEW", d, 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-12"))

_r2_fundamentals = [
    _make_fundamentals_row("FXE", "ARQ", "2026-11-10", "2026-09-30", "2026-Q3", 1.10, 1000000, 1050000, 1100000, "2026-11-12"),
    _make_fundamentals_row("FXB", "ARQ", "2026-11-10", "2026-09-30", "2026-Q3", 1.50, 2000000, 5000000, 3000000, "2026-11-12"),
]

_r2_fred = []
for d in _r2_sessions_new:
    _r2_fred.append(_make_fred_obs(d, d, "5.25"))
    _r2_fred.append(_make_fred_obs(d, d, "4.15"))

RUN_R2 = RunSpec(
    run_date="2026-11-12",
    mode="incremental",
    deliveries={
        ("sharadar", "tickers"): _r2_tickers,
        ("sharadar", "stocks"): _r2_stocks,
        ("sharadar", "daily"): _r2_daily,
        ("sharadar", "funds"): _r2_funds,
        ("sharadar", "actions"): _r2_actions,
        ("sharadar", "fundamentals"): _r2_fundamentals,
        ("alpaca", "daily_bars"): _r2_alpaca,
        ("fred", "series_observations"): _r2_fred,
    },
    allow_missing=ALLOW_MISSING_COMMON,
)


_r3_gap_sessions = ["2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]

_r3_tickers = list(_r2_tickers)

_r3_stocks: list[dict[str, Any]] = []
_r3_daily: list[dict[str, Any]] = []
_r3_alpaca: list[dict[str, Any]] = []

for d in _r3_gap_sessions:
    for sym in ["FXA", "FXB", "FXC_NEW", "FXD_NEW", "FXE", "FXF", "FXH", "NANO"]:
        if sym == "FXB":
            close_val = 25.0
            close_unadj = 25.0
            vol = 400000.0
            alpaca_vol = 400000.0
        elif sym == "FXA":
            close_val = 50.0
            close_unadj = 50.0
            vol = 200000.0
            alpaca_vol = 200000.0
        else:
            close_val = 100.0
            close_unadj = 100.0
            vol = 100000.0
            alpaca_vol = 100000.0
        _r3_stocks.append(_make_stocks_row(sym, d, close_val, close_val * 1.05, close_val * 0.99, close_val, vol, close_val, close_unadj, "2026-11-22"))
        _r3_daily.append(_make_daily_row(sym, d, "2026-11-22"))
        _r3_alpaca.append(_make_alpaca_row(sym, d, close_val, alpaca_vol))

_r3_funds = [_make_stocks_row("SPY", d, 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-22") for d in _r3_gap_sessions]

_r3_stocks.append(_make_stocks_row("FXH", "2026-09-15", 100.0, 105.0, 99.0, 100.0, 150000.0, 100.0, 100.0, "2026-11-22"))

_r3_actions = [
    _make_actions_row("2020-05-15", "split", "FXH", "Theta Technologies", 2.000000),
]

_r3_fundamentals = [
    _make_fundamentals_row("FXA", "ARQ", "2026-10-20", "2026-09-30", "2026-Q3", 2.00, 2000000, 10000000, 4000000, "2026-11-22"),
]

_r3_fred = []
for d in _r3_gap_sessions:
    _r3_fred.append(_make_fred_obs(d, "2026-11-22", "5.25"))
    _r3_fred.append(_make_fred_obs(d, "2026-11-22", "4.15"))

RUN_R3 = RunSpec(
    run_date="2026-11-22",
    mode="incremental",
    deliveries={
        ("sharadar", "tickers"): _r3_tickers,
        ("sharadar", "stocks"): _r3_stocks,
        ("sharadar", "daily"): _r3_daily,
        ("sharadar", "funds"): _r3_funds,
        ("sharadar", "actions"): _r3_actions,
        ("sharadar", "fundamentals"): _r3_fundamentals,
        ("alpaca", "daily_bars"): _r3_alpaca,
        ("fred", "series_observations"): _r3_fred,
    },
    allow_missing=ALLOW_MISSING_COMMON,
)


_r4_sessions = ["2026-11-23", "2026-11-24", "2026-11-25"]

_r4_tickers = [
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-25"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-25"),
    _make_tickers_row("FXC_NEW", 900003, "Gamma Ltd", "2026-11-25"),
    _make_tickers_row("FXD_NEW", 900004, "Delta Co", "2026-11-25"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-25"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-25"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-25", isdelisted="Y", lastpricedate="2016-11-15"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-25"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-25", siccode=3559),
    _make_tickers_row("SPY", 118691, "SPDR S&P 500 ETF Trust", "2026-11-25", table="SFP"),
    _make_tickers_row("FXA", 900001, "Alpha Corp", "2026-11-25", table="SF1"),
    _make_tickers_row("FXB", 900002, "Beta Inc", "2026-11-25", table="SF1"),
    _make_tickers_row("FXC_NEW", 900003, "Gamma Ltd", "2026-11-25", table="SF1"),
    _make_tickers_row("FXD_NEW", 900004, "Delta Co", "2026-11-25", table="SF1"),
    _make_tickers_row("FXE", 900005, "Epsilon Group", "2026-11-25", table="SF1"),
    _make_tickers_row("FXF", 900006, "Zeta Systems", "2026-11-25", table="SF1"),
    _make_tickers_row("FXG", 900007, "Eta Holdings", "2026-11-25", isdelisted="Y", lastpricedate="2016-11-15", table="SF1"),
    _make_tickers_row("FXH", 900008, "Theta Technologies", "2026-11-25", table="SF1"),
    _make_tickers_row("NANO", 900009, "Forge Nano", "2026-11-25", siccode=3559, table="SF1"),
]

_r4_stocks: list[dict[str, Any]] = []
_r4_daily: list[dict[str, Any]] = []
_r4_alpaca: list[dict[str, Any]] = []

for d in _r4_sessions:
    for sym in ["FXA", "FXB", "FXC_NEW", "FXD_NEW", "FXE", "FXF", "FXH", "NANO"]:
        if sym == "FXB":
            close_val = 25.0
            close_unadj = 25.0
            vol = 400000.0
            alpaca_vol = 400000.0
        elif sym == "FXA":
            close_val = 50.0
            close_unadj = 50.0
            vol = 200000.0
            alpaca_vol = 200000.0
        else:
            close_val = 100.0
            close_unadj = 100.0
            vol = 100000.0
            alpaca_vol = 100000.0
        _r4_stocks.append(_make_stocks_row(sym, d, close_val, close_val * 1.05, close_val * 0.99, close_val, vol, close_val, close_unadj, "2026-11-25"))
        _r4_daily.append(_make_daily_row(sym, d, "2026-11-25"))
        _r4_alpaca.append(_make_alpaca_row(sym, d, close_val, alpaca_vol))

_r4_funds = [_make_stocks_row("SPY", d, 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-25") for d in _r4_sessions]

_r4_stocks.append(_make_stocks_row("FXH", "2026-08-20", 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-25"))

_r4_fred = []
for d in _r4_sessions:
    _r4_fred.append(_make_fred_obs(d, "2026-11-25", "5.25"))
    _r4_fred.append(_make_fred_obs(d, "2026-11-25", "4.15"))

RUN_R4 = RunSpec(
    run_date="2026-11-25",
    mode="incremental",
    deliveries={
        ("sharadar", "tickers"): _r4_tickers,
        ("sharadar", "stocks"): _r4_stocks,
        ("sharadar", "daily"): _r4_daily,
        ("sharadar", "funds"): _r4_funds,
        ("alpaca", "daily_bars"): _r4_alpaca,
        ("fred", "series_observations"): _r4_fred,
    },
    allow_missing=ALLOW_MISSING_COMMON + ("sharadar.actions", "sharadar.fundamentals"),
)

_r4_corr_stocks = [
    _make_stocks_row("FXH", "2026-08-03", 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-25"),
    _make_stocks_row("FXH", "2026-08-04", 100.0, 105.0, 99.0, 100.0, 100000.0, 100.0, 100.0, "2026-11-25"),
]

RUN_R4_CORRECTION = RunSpec(
    run_date="2026-11-25",
    mode="correction",
    deliveries={
        ("sharadar", "tickers"): _r4_tickers,
        ("sharadar", "stocks"): _r4_corr_stocks,
    },
)


_r5_sessions = ["2026-11-27"]

_r5_tickers = list(_r4_tickers)
_r5_stocks: list[dict[str, Any]] = []
_r5_daily: list[dict[str, Any]] = []
_r5_alpaca: list[dict[str, Any]] = []

for d in _r5_sessions:
    for sym in ["FXA", "FXB", "FXC_NEW", "FXD_NEW", "FXE", "FXF", "FXH", "NANO"]:
        if sym == "FXB":
            close_val = 25.0
            close_unadj = 25.0
            vol = 400000.0
            alpaca_vol = 400000.0
        elif sym == "FXA":
            close_val = 50.0
            close_unadj = 50.0
            vol = 200000.0
            alpaca_vol = 200000.0
        else:
            close_val = 100.0
            close_unadj = 100.0
            vol = 100000.0
            alpaca_vol = 100000.0
        _r5_stocks.append(_make_stocks_row(sym, d, close_val, close_val * 1.05, close_val * 0.99, close_val, vol, close_val, close_unadj, "2026-11-27"))
        _r5_daily.append(_make_daily_row(sym, d, "2026-11-27"))
        _r5_alpaca.append(_make_alpaca_row(sym, d, close_val, alpaca_vol))

_r5_funds = [_make_stocks_row("SPY", d, 500.0, 505.0, 495.0, 500.0, 5000000.0, 500.0, 500.0, "2026-11-27") for d in _r5_sessions]

_r5_fred = []
for d in _r5_sessions:
    _r5_fred.append(_make_fred_obs(d, "2026-11-27", "5.25"))
    _r5_fred.append(_make_fred_obs(d, "2026-11-27", "4.15"))

RUN_R5 = RunSpec(
    run_date="2026-11-27",
    mode="incremental",
    deliveries={
        ("sharadar", "tickers"): _r5_tickers,
        ("sharadar", "stocks"): _r5_stocks,
        ("sharadar", "daily"): _r5_daily,
        ("sharadar", "funds"): _r5_funds,
        ("alpaca", "daily_bars"): _r5_alpaca,
        ("fred", "series_observations"): _r5_fred,
    },
    allow_missing=ALLOW_MISSING_COMMON + ("sharadar.actions", "sharadar.fundamentals"),
)


_r5b_stocks = [
    _make_stocks_row("FXA", "2026-11-27", 50.0, 52.5, 49.5, 50.0, 200000.0, 50.0, 50.0, "2026-11-27"),
    _make_stocks_row("FXA", "2026-11-27", 50.0, 55.0, 49.5, 55.0, 200000.0, 55.0, 55.0, "2026-11-27"),
]

RUN_R5B = RunSpec(
    run_date="2026-11-27",
    mode="incremental",
    deliveries={
        ("sharadar", "stocks"): _r5b_stocks,
    },
)

RUNS: list[RunSpec] = [RUN_R0, RUN_R1, RUN_R2, RUN_R3, RUN_R4, RUN_R5]

MAIN_LANDING_RUNS: list[RunSpec] = [RUN_R0, RUN_R1, RUN_R2, RUN_R3, RUN_R4, RUN_R4_CORRECTION, RUN_R5]

ALL_RUNS: list[RunSpec] = [RUN_R0, RUN_R1, RUN_R2, RUN_R3, RUN_R4, RUN_R4_CORRECTION, RUN_R5, RUN_R5B]

ALLOW_MISSING_BY_RUN: dict[str, set[str]] = {r.run_date: set(r.allow_missing) for r in RUNS}

