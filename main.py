import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError
import psycopg
from psycopg.rows import dict_row
import pandas as pd
import seaborn as sns
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt

# Windows 콘솔 UTF-8 출력 보완
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# 로컬/Windows 시간대 및 작업 디렉터리 설정
os.environ["TZ"] = "Asia/Seoul"
if hasattr(time, "tzset"):
    time.tzset()

WORK = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
os.chdir(WORK)
_env_path = WORK / ".env"
if not _env_path.exists() and hasattr(sys, "_MEIPASS"):
    _bundled_env = Path(sys._MEIPASS) / ".env"
    if _bundled_env.exists():
        _env_path = _bundled_env
load_dotenv(dotenv_path=_env_path, encoding="utf-8")

print(sys.version.split()[0], os.getcwd(), time.strftime("%Y-%m-%d %H:%M"))

# 환경변수 로드
db_url = os.getenv("POST_TEAM_URL", "").strip()
if db_url:
    os.environ["DATABASE_URL"] = db_url.replace("postgresql://", "postgresql+psycopg://")

_DEFAULT_FREE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]
API_KEY = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
MODEL = os.getenv("GEMINI_API_MODEL", _DEFAULT_FREE_MODELS[0]).strip() or _DEFAULT_FREE_MODELS[0]
_env_models = [m.strip() for m in os.getenv("GEMINI_API_MODELS", "").split(",") if m.strip()]
MODELS = list(dict.fromkeys([MODEL, *(_env_models or _DEFAULT_FREE_MODELS)]))
_model_idx = 0


def connect():
    if not db_url:
        raise RuntimeError("POST_TEAM_URL 환경변수가 설정되지 않았습니다.")
    return psycopg.connect(db_url, row_factory=dict_row)


# ===============================================================
# 상품 조회 툴
def select_product(where_clause: str = None):
    with connect() as conn:
        query = "SELECT * FROM product_code"
        if where_clause:
            safe_where = re.sub(r"남녀\s+공용", "남녀공용", where_clause)
            query += f" WHERE {safe_where}"
        row = conn.execute(query).fetchall()
        return {
            "total_count": len(row),
            "data": row,
        }


def select_review(where_clause: str = None):
    with connect() as conn:
        query = "SELECT * FROM reviews"
        if where_clause:
            safe_where = re.sub(r"\b(FROM|JOIN)\s+product(?:_code)?\b", r"\1 product_code", where_clause, flags=re.IGNORECASE)
            safe_where = re.sub(r"남녀\s+공용", "남녀공용", safe_where)
            safe_where = re.sub(
                r"\b(FROM|JOIN)\s+product_code\b|\bproduct_code\b",
                lambda m: m.group(0) if m.group(1) else "product",
                safe_where,
                flags=re.IGNORECASE,
            )
            query += f" WHERE {safe_where}"
        row = conn.execute(query).fetchall()
        return {
            "total_count": len(row),
            "data": row,
        }


# 카테고리를 조회하는 툴
def select_category(where_clause: str = None):
    with connect() as conn:
        query = "SELECT * FROM category"
        if where_clause is not None:
            query += f" WHERE {where_clause}"
        row = conn.execute(query).fetchall()
        return {
            "total_count": len(row),
            "data": row,
        }


TOOLS = {
    "select_product": select_product,
    "select_review": select_review,
    "select_category": select_category,
}


def spec(name, desc, required=None, **args):
    return types.FunctionDeclaration(
        name=name,
        description=desc,
        parameters_json_schema={
            "type": "object",
            "properties": {k: {"type": t} for k, t in args.items()},
            "required": required if required is not None else list(args),
        },
    )


info = [
    "옷감·소재",
    "사이즈·핏",
    "착용감",
    "활동성",
    "색감·색상",
    "디자인",
    "마감·품질",
    "가격",
    "배송",
    "반품·환불",
    "기타",
]

specs = [
    spec(
        "select_product",
        """상품을 조회합니다. 인자 값을 비우면 전체 상품 목록을 조회합니다.
        테이블 컬럼: code(상품코드), product(실제 상품 이름), category_code(카테고리 분류 코드), gender(성별 분류), season(추천 계절)
        gender 값은 '남성', '여성', '남녀공용' 등이 콤마로 함께 저장될 수 있으므로(예: '남성,남녀공용') 띄어쓰기 없이 gender LIKE '%남녀공용%' 형태로 조회하세요.
        where_clause에는 'WHERE' 단어를 제외한 SQL 조건식만 작성하세요.""",
        required=[],
        where_clause="string",
    ),
    spec(
        "select_review",
        f"""리뷰를 조회합니다.
        테이블 컬럼: review_code(리뷰코드), product(상품코드), review_id(작성자), buy_option(구매옵션), rating(숫자로된 별점), review(내용), written_on(작성일), classfy(분류 배열/문자열)
        where_clause에는 SQL WHERE 절에 들어갈 조건식만 작성하세요. (예: "product = '428049987' AND rating = 5")
        classfy의 분류는{info}로 되어있어 해당하는 키워드의 리뷰를 조회할때는 (where classfy Like '%착용감%') 형식으로 작성""",
        required=[],
        where_clause="string",
    ),
    spec(
        "select_category",
        """카테고리를 조회합니다. 인자 값을 비우면 전체 카테고리 정보를 조회합니다.
        테이블 컬럼: category_code(카테고리 분류 번호, product_code 테이블의 category_code와 동일), category_name(의류 종류 분류명), category_type(대/중/소분류 구분 번호, 숫자), b_cat(대분류), c_cat(중분류)
        where_clause에는 'WHERE' 단어를 제외한 SQL 조건식만 작성하세요.""",
        required=[],
        where_clause="string",
    ),
]

SYSTEM = (
    """너는 쇼핑몰 리뷰 데이터베이스(Neon PostgreSQL) 분석 에이전트야.
    사용자가 어떤 형태로 자유롭게 질문하더라도 반드시 제공된 도구를 사용해 실제 DB 데이터를 조회한 뒤 답하라.
    - 답변 시 항목별/키워드별/별점별 수치나 건수가 있다면 표 또는 글머리 기호로 명확히 제시하라.
    - ["옷감·소재", "사이즈·핏", "착용감", "활동성", "색감·색상", "디자인", "마감·품질", "가격", "배송", "반품·환불", "기타"]로 분류한 기준을 토대로 classfy컬럼에 저장되어있다. classfy에 적힌 키워드가 있으면 review테이블을 참고하라
    - 상품의 이름과 성별(예: '남녀 공용' -> '남녀공용')의 띄어쓰기는 고려하지 말고, 조건 조회 결과가 0건이면 전체 조회(인자 생략) 또는 LIKE 조건으로 다시 확인한 뒤 답하라.
    - 추천을 해줄 때, 질문자의 기준으로 추천을 해주되, 별점이 높고, 상품의 리뷰들 중 긍정 리뷰가 많은 것들 위주로 상품을 추천하라.
    단, 그래도 찾기가 어려우면 질문자에게 조금 더 자세한 정보를 얻기 위해서 재 질문을 하라.
    - SQL에서 불러와야할 값을 찾을때는 Spec에 있는 컬럼을 참고해 '컬럼이름 = 원하는값' 으로 답변을 출력해라. 필요하다면 and,or 연산을 사용해라.
      SQL 답변 예시 : 'review_code = 7663422 and rating = 5'
    - 하위/상위의 결과를 불러올 경우 이후 'order by 비교컬럼 ASC/DESC'을 사용하고 상위 n개를 불러올경우 ASC/DESC 이후 'LIMIT n'을 붙여 사용해라.

    - 답변은 최종 답변에 대해서는 간결하고 정확하게 작성하라."""
)

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")

client = genai.Client(api_key=API_KEY)
GEMINI_TOOLS = [types.Tool(function_declarations=specs)]
messages = []
last_product_rows = None
last_review_rows = None


def _compact_tool_output(out, max_str_len: int = 20):
    if isinstance(out, dict) and isinstance(out.get("data"), list):
        preserve_keys = {"review_code", "product", "product_code", "rating", "written_on", "classfy", "code", "category_code", "gender", "season"}
        compact_rows = []
        kw_counter = Counter()
        rating_counter = Counter()
        product_counter = Counter()
        for row in out["data"]:
            if isinstance(row, dict):
                if row.get("rating") is not None:
                    try:
                        rating_counter[int(float(row["rating"]))] += 1
                    except (TypeError, ValueError):
                        pass
                prod_key = row.get("product") or row.get("product_code")
                if prod_key is not None and "rating" in row:
                    product_counter[str(prod_key)] += 1
                if row.get("classfy") is not None:
                    raw_val = row["classfy"]
                    items = (
                        [str(x).strip().strip('"').strip("'") for x in raw_val]
                        if isinstance(raw_val, list)
                        else [x.strip().strip('"').strip("'") for x in str(raw_val).strip("{}").split(",")]
                    )
                    kw_counter.update([x for x in items if x])
                compact_rows.append(
                    {
                        k: (
                            v
                            if (k in preserve_keys or not isinstance(v, str) or len(v) <= max_str_len)
                            else v[:max_str_len] + "..."
                        )
                        for k, v in row.items()
                    }
                )
            else:
                compact_rows.append(row)
        result = {
            "total_count": out.get("total_count", len(compact_rows)),
            "note": "응답 합계 크기가 커서 긴 본문 필드를 축약했습니다. 집계 시 rating_counts, product_counts, classfy_counts, total_count를 참고하세요.",
        }
        if rating_counter:
            result["rating_counts"] = {k: rating_counter[k] for k in sorted(rating_counter.keys(), reverse=True)}
        if product_counter:
            result["product_counts"] = dict(product_counter.most_common())
        if kw_counter:
            result["classfy_counts"] = dict(kw_counter.most_common())
        result["data"] = compact_rows
        return result
    return out


def _format_tool_results(tool_calls, raw_outputs, max_total_chars: int = 40000):
    texts = [str(out) for out in raw_outputs]
    total_len = sum(len(t) for t in texts)
    if total_len > max_total_chars:
        texts = [str(_compact_tool_output(out)) for out in raw_outputs]
        per_limit = max(1200, max_total_chars // max(1, len(texts)))
        texts = [t[:per_limit] + "...(truncated)" if len(t) > per_limit else t for t in texts]
    return [
        types.Part.from_function_response(name=call.name, response={"result": text})
        for call, text in zip(tool_calls, texts)
    ]


def _trim_messages_for_context(max_chars: int = 160000):
    """컨텍스트 한도 초과를 방지하기 위해 오래된 도구 결과와 이전 턴을 정리합니다."""
    if sum(len(str(m)) for m in messages) <= max_chars:
        return

    # 1단계: 가장 최근 2개 메시지 이전의 오래된 function_response 내용을 축약
    cutoff = max(0, len(messages) - 2)
    for i in range(cutoff):
        msg = messages[i]
        if getattr(msg, "role", None) == "user" and getattr(msg, "parts", None):
            for part in msg.parts:
                fn_resp = getattr(part, "function_response", None)
                if fn_resp and isinstance(fn_resp.response, dict):
                    c = fn_resp.response.get("result", "")
                    if isinstance(c, str) and len(c) > 400:
                        fn_resp.response["result"] = c[:300] + "...(이전 턴 도구 결과 축약)"

    # 2단계: 여전히 크면 가장 오래된 사용자 질문 턴 단위로 제거 (최소 현재 질문 턴은 유지)
    while sum(len(str(m)) for m in messages) > max_chars and len(messages) > 2:
        next_user_idx = next(
            (
                idx
                for idx in range(1, len(messages))
                if getattr(messages[idx], "role", None) == "user"
                and any(getattr(p, "text", None) for p in (getattr(messages[idx], "parts", None) or []))
            ),
            None,
        )
        if next_user_idx is None:
            break
        del messages[:next_user_idx]


def send_message(msg: str, on_log=None) -> str:
    """사용자 메시지를 LLM에 전송하고 도구 호출 로그를 기록하며 최종 답변을 반환합니다."""
    global last_product_rows, last_review_rows, _model_idx
    turn_saved_product_rows = None
    turn_saved_review_rows = None
    messages.append(types.Content(role="user", parts=[types.Part.from_text(text=msg)]))

    def _emit(text: str):
        print(text)
        if on_log is not None:
            on_log(text)

    tool_count = 0
    saw_unfiltered_review = False
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        tools=GEMINI_TOOLS,
        max_output_tokens=2000,
    )
    while True:
        _trim_messages_for_context()
        sent_count = len(messages)
        resp = None
        last_err = None
        for model_offset in range(len(MODELS)):
            curr_idx = (_model_idx + model_offset) % len(MODELS)
            curr_model = MODELS[curr_idx]
            try:
                for attempt in range(3):
                    try:
                        resp = client.models.generate_content(
                            model=curr_model,
                            contents=messages,
                            config=config,
                        )
                        _model_idx = curr_idx
                        break
                    except APIError as e:
                        err_text = str(e).lower()
                        if ("token" in err_text or "too long" in err_text or "exceeds" in err_text) and attempt < 2:
                            _trim_messages_for_context(max_chars=80000 // (attempt + 1))
                            sent_count = len(messages)
                            continue
                        raise
                if resp is not None:
                    break
            except APIError as e:
                last_err = e
                code = getattr(e, "code", None)
                err_text = str(e).lower()
                is_quota_or_unavailable = (
                    code in (404, 429, 500, 503)
                    or "resource_exhausted" in err_text
                    or "quota" in err_text
                    or "unavailable" in err_text
                    or "not_found" in err_text
                )
                if is_quota_or_unavailable and model_offset + 1 < len(MODELS):
                    next_model = MODELS[(curr_idx + 1) % len(MODELS)]
                    _emit(f"[엔진 전환] {curr_model} 제한/오류({code}) → {next_model}")
                    continue
                raise
        if resp is None and last_err is not None:
            raise last_err

        candidate_content = resp.candidates[0].content if resp.candidates else types.Content(role="model", parts=[])
        messages.append(candidate_content)

        tool_calls = [p.function_call for p in (candidate_content.parts or []) if getattr(p, "function_call", None)]
        if not tool_calls:
            if tool_count > 0:
                last_product_rows = turn_saved_product_rows
                last_review_rows = turn_saved_review_rows
            answer = "".join(p.text for p in (candidate_content.parts or []) if getattr(p, "text", None) and not getattr(p, "thought", False))
            _emit(f"[최종 답] 보낸 메시지 {sent_count}개, 총 도구 {tool_count}회 호출")
            print(answer)
            return answer

        raw_outputs = []
        turn_product_rows = []
        turn_review_rows = []
        turn_has_filtered_review = False
        turn_has_unfiltered_review = False
        for call in tool_calls:
            call_args = dict(call.args or {})
            out = TOOLS[call.name](**call_args)
            tool_count += 1
            _emit(f"[도구 {tool_count}회차] 보낸 메시지 {sent_count}개 → 도구 요청: {call.name} {call_args}")
            raw_outputs.append(out)
            if isinstance(out, dict) and isinstance(out.get("data"), list):
                if call.name == "select_product" and out["data"]:
                    turn_product_rows.extend(out["data"])
                elif call.name == "select_review" and out["data"]:
                    turn_review_rows.extend(out["data"])
                    if call_args.get("where_clause"):
                        turn_has_filtered_review = True
                    else:
                        turn_has_unfiltered_review = True

        if turn_product_rows:
            turn_saved_product_rows = turn_product_rows
        if turn_review_rows:
            if turn_has_filtered_review and saw_unfiltered_review:
                turn_saved_review_rows = list(turn_review_rows)
                saw_unfiltered_review = False
            elif turn_saved_review_rows is None:
                turn_saved_review_rows = list(turn_review_rows)
            else:
                turn_saved_review_rows.extend(turn_review_rows)
            if turn_has_unfiltered_review and not turn_has_filtered_review:
                saw_unfiltered_review = True

        results = _format_tool_results(tool_calls, raw_outputs)
        messages.append(types.Content(role="user", parts=results))


def _setup_kr_font_for_viz():
    plt.rcParams["axes.unicode_minus"] = False
    if sys.platform.startswith("linux") and not os.path.exists("/usr/share/fonts/truetype/nanum"):
        subprocess.run(["apt-get", "-qq", "update"], check=False)
        subprocess.run(["apt-get", "-qq", "install", "-y", "fonts-nanum"], check=False)
    for _d in ["/usr/share/fonts", "C:/Windows/Fonts", "/System/Library/Fonts"]:
        if os.path.exists(_d):
            for _fp in fm.findSystemFonts(fontpaths=[_d]):
                if any(k in os.path.basename(_fp).lower() for k in ["nanum", "malgun", "applegothic"]):
                    try:
                        fm.fontManager.addfont(_fp)
                    except Exception:
                        pass
    _avail = {f.name for f in fm.fontManager.ttflist}
    _chosen = next((n for n in ["NanumGothic", "NanumBarunGothic", "Malgun Gothic", "AppleGothic"] if n in _avail), None)
    _path = None
    if _chosen:
        for _f in fm.fontManager.ttflist:
            if _f.name == _chosen and os.path.exists(_f.fname):
                _path = _f.fname
                break
        plt.rcParams["font.family"] = _chosen
        plt.rcParams["font.sans-serif"] = [_chosen]
        sns.set_theme(style="whitegrid", rc={"font.family": _chosen, "font.sans-serif": [_chosen], "axes.unicode_minus": False})
    else:
        sns.set_theme(style="whitegrid", rc={"axes.unicode_minus": False})
    return fm.FontProperties(fname=_path) if _path else None


def _extract_total_reviews_from_answer(answer: str):
    """LLM 답변 텍스트에서 전체/대상 리뷰 건수를 추출합니다."""
    if not answer:
        return None
    patterns = [
        r"(?:총계|합계|전체\s*리뷰|대상\s*리뷰|총\s*리뷰)[^\n\d]{0,20}\**(\d[\d,]*)\**\s*(?:건|개)",
        r"총\s*\**(\d[\d,]*)\**\s*(?:건|개)(?:\s*의?\s*리뷰)?",
    ]
    for pat in patterns:
        m = re.search(pat, answer)
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def _kw_pattern(kw: str) -> str:
    parts = [re.escape(p) for p in kw.split("·")]
    return r"[·/,\s]?".join(parts)


def _extract_keyword_counts_from_answer(answer: str):
    """LLM 답변 텍스트에서 키워드별 언급 건수/횟수 및 비율을 추출합니다."""
    if not answer:
        return []
    found = []
    seen = set()

    # 1차: 마크다운 표 행에서 등장 순서대로 추출
    for line in answer.splitlines():
        if "|" not in line or re.match(r"^\s*\|?[\s\-:|]+\|?\s*$", line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        for kw in info:
            if kw in seen:
                continue
            kw_pat = _kw_pattern(kw)
            matched_idx = next((idx for idx, c in enumerate(cells) if re.search(kw_pat, c)), None)
            if matched_idx is None:
                continue
            cnt_val = None
            pct_val = None
            for cell in cells[matched_idx + 1:]:
                if cnt_val is None and "%" not in cell:
                    m_cnt = re.search(r"^\**\s*(\d[\d,]*)\**\s*(?:건|회|개)?(?:\s*\(|$)", cell)
                    if m_cnt:
                        cnt_val = int(m_cnt.group(1).replace(",", ""))
                if pct_val is None:
                    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", cell)
                    if m_pct:
                        pct_val = float(m_pct.group(1))
            if cnt_val is not None:
                found.append((kw, cnt_val, pct_val))
                seen.add(kw)

    if len(found) >= 2:
        return found

    # 2차: 일반 문장/목록 형식 추출 (예: - **옷감·소재**: 38건 (46.9%))
    for line in answer.splitlines():
        for kw in info:
            if kw in seen:
                continue
            kw_pat = _kw_pattern(kw)
            m_kw = re.search(kw_pat, line)
            if not m_kw:
                continue
            rest = line[m_kw.end():]
            m_cnt = re.search(r"^[^\n\d%]{0,20}?\**(\d[\d,]*)\**\s*(?:건|회|개)", rest)
            if m_cnt:
                cnt_val = int(m_cnt.group(1).replace(",", ""))
                m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", rest)
                pct_val = float(m_pct.group(1)) if m_pct else None
                found.append((kw, cnt_val, pct_val))
                seen.add(kw)

    found.sort(key=lambda x: x[1], reverse=True)
    return found


def _extract_rating_counts_from_answer(answer: str):
    """LLM 답변 텍스트에서 별점(5~1점)별 리뷰 건수, 비율, 총계를 추출합니다."""
    if not answer:
        return {}, None
    lines = answer.splitlines()
    found = {}

    for line_idx, line in enumerate(lines):
        if "|" in line:
            if re.match(r"^\s*\|?[\s\-:|]+\|?\s*$", line):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            for score in [5, 4, 3, 2, 1]:
                if score in found:
                    continue
                stars = "★" * score
                matched_idx = None
                for idx, c in enumerate(cells[:2]):
                    if re.search(rf"(?:^|\b|\s|\*){score}\s*점", c) or (stars in c and ("★" * (score + 1)) not in c):
                        matched_idx = idx
                        break
                    if idx == 0 and re.match(rf"^\**\s*{score}\s*\**$", c):
                        # 헤더에 별점/평점이 있거나 앞뒤 행이 점수 형식인 경우에만 허용
                        if any("점" in l or "별점" in l or "rating" in l.lower() for l in lines[max(0, line_idx - 2):line_idx + 1]):
                            matched_idx = idx
                            break
                if matched_idx is None:
                    continue
                cnt_val = None
                pct_val = None
                for cell in cells[matched_idx + 1:]:
                    if cnt_val is None and "%" not in cell:
                        m_cnt = re.search(r"^\**\s*(\d[\d,]*)\**\s*(?:건|개|회)?(?:\s*\(|$)", cell)
                        if m_cnt:
                            cnt_val = int(m_cnt.group(1).replace(",", ""))
                    if pct_val is None:
                        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", cell)
                        if m_pct:
                            pct_val = float(m_pct.group(1))
                if cnt_val is not None:
                    found[score] = (cnt_val, pct_val)
        else:
            for score in [5, 4, 3, 2, 1]:
                if score in found:
                    continue
                stars = "★" * score
                m_score = re.search(rf"(?:^|[\s\-\*\•·])(?:\**{score}\s*점\**|{re.escape(stars)}(?!★))", line)
                if not m_score:
                    continue
                rest = line[m_score.end():]
                m_cnt = re.search(r"^[^\n\d%]{0,20}?\**(\d[\d,]*)\**\s*(?:건|개|회)", rest)
                if m_cnt:
                    cnt_val = int(m_cnt.group(1).replace(",", ""))
                    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", rest)
                    pct_val = float(m_pct.group(1)) if m_pct else None
                    found[score] = (cnt_val, pct_val)

    if len(found) < 2:
        return {}, None

    total_cnt = _extract_total_reviews_from_answer(answer)
    sum_cnt = sum(c for c, _ in found.values())
    if total_cnt is None or total_cnt < sum_cnt:
        total_cnt = sum_cnt
    return found, total_cnt


def _extract_product_stats_from_answer(answer: str, df_prod_key: pd.DataFrame):
    """LLM 답변 텍스트에서 상품별 리뷰 건수 및 평균 별점을 추출합니다."""
    if not answer or df_prod_key.empty:
        return {}

    prod_entries = sorted(
        [(str(r["code"]), str(r["product"])) for _, r in df_prod_key.iterrows()],
        key=lambda x: len(x[1]),
        reverse=True,
    )

    def _match_product(text: str):
        for code, pname in prod_entries:
            if code and re.search(rf"\b{re.escape(code)}\b", text):
                return code, pname
        for code, pname in prod_entries:
            if pname and pname in text:
                return code, pname
        return None, None

    matched = {}
    lines = answer.splitlines()
    count_col_idx = None
    rating_col_idx = None

    for i, line in enumerate(lines):
        if "|" in line:
            if re.match(r"^\s*\|?[\s\-:|]+\|?\s*$", line):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            # 테이블 헤더 감지
            if i + 1 < len(lines) and re.match(r"^\s*\|?[\s\-:|]+\|?\s*$", lines[i + 1]):
                count_col_idx = None
                rating_col_idx = None
                for idx, h in enumerate(cells):
                    hl = h.lower()
                    if any(k in hl for k in ["리뷰수", "리뷰 수", "리뷰건수", "리뷰 건수", "건수", "개수"]) or ("리뷰" in hl and "별점" not in hl and "평점" not in hl):
                        count_col_idx = idx
                    elif any(k in hl for k in ["평균별점", "평균 별점", "별점", "평점", "rating"]):
                        rating_col_idx = idx
                continue

            code, pname = _match_product(line)
            if code is None:
                continue

            cnt_val = None
            rating_val = None
            if count_col_idx is not None and count_col_idx < len(cells):
                m_cnt = re.search(r"(\d[\d,]*)\s*(?:개|건|회)?", cells[count_col_idx])
                if m_cnt and "." not in cells[count_col_idx]:
                    cnt_val = int(m_cnt.group(1).replace(",", ""))
            if rating_col_idx is not None and rating_col_idx < len(cells):
                m_rat = re.search(r"(\d+(?:\.\d+)?)", cells[rating_col_idx])
                if m_rat:
                    rating_val = float(m_rat.group(1))

            # 헤더 매핑이 없거나 누락된 경우 행 내 셀에서 추론
            prod_cell_idx = next(
                (idx for idx, c in enumerate(cells) if (code in c or (pname and pname in c))),
                -1,
            )
            for idx, cell in enumerate(cells):
                if idx <= prod_cell_idx:
                    continue
                if cnt_val is None and "%" not in cell:
                    m_cnt = re.search(r"^\**\s*(\d[\d,]*)\**\s*(?:개|건|회)(?:\s*\(|$)", cell)
                    if m_cnt:
                        cnt_val = int(m_cnt.group(1).replace(",", ""))
                if rating_val is None:
                    m_rat = re.search(r"(?:★\s*)?(\d+\.\d+)\s*(?:점)?", cell)
                    if m_rat:
                        rating_val = float(m_rat.group(1))

            matched[code] = (cnt_val, rating_val)
        else:
            count_col_idx = None
            rating_col_idx = None
            code, pname = _match_product(line)
            if code is None:
                continue
            m_cnt = re.search(r"(\d[\d,]*)\s*(?:개|건|회)", line)
            cnt_val = int(m_cnt.group(1).replace(",", "")) if m_cnt else None
            m_rat = re.search(r"(?:별점|평점|★)\s*[:：]?\s*(\d+(?:\.\d+)?)|(\d+\.\d+)\s*점", line)
            rating_val = float(m_rat.group(1) or m_rat.group(2)) if m_rat else None
            prev_cnt, prev_rat = matched.get(code, (None, None))
            matched[code] = (cnt_val if cnt_val is not None else prev_cnt, rating_val if rating_val is not None else prev_rat)

    return matched


def prepare_review_summary(message: str = "", answer: str = ""):
    """직전 도구 조회 결과(및 LLM 답변 수치)를 기반으로 요약 DataFrame과 차트 제목을 생성합니다."""
    product_rows = last_product_rows if last_product_rows is not None else select_product()["data"]
    if last_review_rows is not None:
        review_rows = last_review_rows
    elif last_product_rows is not None:
        codes = [str(r["code"]).replace("'", "''") for r in last_product_rows if r.get("code") is not None]
        if codes:
            in_list = ", ".join(f"'{c}'" for c in codes)
            review_rows = select_review(f"product IN ({in_list})")["data"]
        else:
            review_rows = []
    else:
        review_rows = select_review()["data"]

    df_prod = pd.DataFrame(product_rows)
    df_rev = pd.DataFrame(review_rows)
    if df_rev.empty and not answer:
        return pd.DataFrame(), pd.DataFrame(), ""

    df_rev_copy = df_rev.copy()
    if not df_rev_copy.empty:
        if "review_code" in df_rev_copy.columns:
            df_rev_copy = df_rev_copy.drop_duplicates(subset=["review_code"])
        df_rev_copy["rating_num"] = pd.to_numeric(df_rev_copy["rating"], errors="coerce")

    answer_kw_counts = _extract_keyword_counts_from_answer(answer)
    answer_rating_counts, answer_rating_total = _extract_rating_counts_from_answer(answer)

    is_rating_query = (
        ("별점" in message or "rating" in message.lower()) and "상품별" not in message
    ) or (len(answer_rating_counts) >= 2 and not any(k in message for k in ["키워드", "불만", "분류", "언급", "장점", "단점", "주제", "상품명", "상품별"]))
    is_keyword_query = (
        any(k in message for k in ["키워드", "불만", "분류", "언급", "장점", "단점", "주제", "항목", "속성"])
        or "classfy" in message.lower()
        or (len(answer_kw_counts) >= 3 and not is_rating_query and not any(k in message for k in ["상품명", "상품별"]))
    )

    if is_keyword_query:
        answer_total = _extract_total_reviews_from_answer(answer)
        total_rev = answer_total if answer_total is not None else int(len(df_rev_copy))
        safe_total = total_rev if total_rev > 0 else 1
        if len(answer_kw_counts) >= 2:
            rows = [
                {
                    "키워드": kw,
                    "언급횟수": cnt,
                    "비율(%)": pct if pct is not None else round((cnt / safe_total) * 100, 1),
                }
                for kw, cnt, pct in answer_kw_counts
            ]
            summary_df = pd.DataFrame(rows).sort_values("언급횟수", ascending=False).reset_index(drop=True)
            top_df = summary_df.head(15).reset_index(drop=True)
            title_text = f"키워드별 언급 횟수 현황 (대상 리뷰 {total_rev:,}건)"
            return summary_df, top_df, title_text

        if "classfy" in df_rev_copy.columns:
            kw_counter = Counter()
            for raw_val in df_rev_copy["classfy"].dropna():
                if isinstance(raw_val, list):
                    items = [str(x).strip().strip('"').strip("'") for x in raw_val]
                else:
                    items = [x.strip().strip('"').strip("'") for x in str(raw_val).strip("{}").split(",")]
                kw_counter.update([x for x in items if x])

            if kw_counter:
                rows = [
                    {
                        "키워드": kw,
                        "언급횟수": int(cnt),
                        "비율(%)": round((cnt / safe_total) * 100, 1),
                    }
                    for kw, cnt in kw_counter.most_common()
                ]
                summary_df = pd.DataFrame(rows)
                top_df = summary_df.head(15).reset_index(drop=True)
                title_text = f"키워드별 언급 횟수 현황 (대상 리뷰 {total_rev:,}건)"
                return summary_df, top_df, title_text

    if is_rating_query:
        if answer_rating_counts:
            total_cnt = int(answer_rating_total)
            safe_total = total_cnt if total_cnt > 0 else 1
            rows = []
            for score in [5, 4, 3, 2, 1]:
                cnt, pct = answer_rating_counts.get(score, (0, None))
                cnt = int(cnt)
                pct = pct if pct is not None else round((cnt / safe_total) * 100, 1)
                rows.append({"별점": f"{score}점 ({'★' * score})", "리뷰수": cnt, "비율(%)": pct})
        else:
            if df_rev_copy.empty:
                return pd.DataFrame(), pd.DataFrame(), ""
            valid_rev = df_rev_copy.dropna(subset=["rating_num"]).copy()
            valid_rev["rating_int"] = valid_rev["rating_num"].astype(int)
            counts = valid_rev.groupby("rating_int").size().to_dict()
            total_cnt = int(len(df_rev_copy))
            safe_total = total_cnt if total_cnt > 0 else 1
            rows = []
            for score in [5, 4, 3, 2, 1]:
                cnt = int(counts.get(score, 0))
                pct = round((cnt / safe_total) * 100, 1)
                rows.append({"별점": f"{score}점 ({'★' * score})", "리뷰수": cnt, "비율(%)": pct})

        top_df = pd.DataFrame(rows)
        summary_df = pd.concat(
            [top_df, pd.DataFrame([{"별점": "총계 (전체)", "리뷰수": total_cnt, "비율(%)": 100.0}])],
            ignore_index=True,
        )
        title_text = f"별점별 리뷰 개수 현황 (총 {total_cnt:,}건)"
        return summary_df, top_df, title_text

    if df_prod.empty or df_rev_copy.empty:
        return pd.DataFrame(), pd.DataFrame(), ""

    if "product" not in df_rev_copy.columns and "product_code" in df_rev_copy.columns:
        df_rev_copy["product"] = df_rev_copy["product_code"]
    df_rev_copy["product"] = df_rev_copy["product"].astype(str)
    df_prod_key = df_prod[["code", "product"]].copy()
    df_prod_key["code"] = df_prod_key["code"].astype(str)

    summary_df = (
        df_rev_copy.groupby("product", as_index=False)
        .agg(리뷰수=("rating_num", "count"), 평균별점=("rating_num", "mean"))
        .merge(df_prod_key, left_on="product", right_on="code", how="left")
    )
    summary_df["상품명"] = summary_df["product_y"].fillna(summary_df["product_x"])
    summary_df["평균별점"] = summary_df["평균별점"].round(2)

    if answer:
        matched_stats = _extract_product_stats_from_answer(answer, df_prod_key)
        if matched_stats:
            summary_df = summary_df[summary_df["product_x"].isin(matched_stats.keys())].copy()
            for code, (cnt_val, rating_val) in matched_stats.items():
                if cnt_val is not None:
                    summary_df.loc[summary_df["product_x"] == code, "리뷰수"] = cnt_val
                if rating_val is not None:
                    summary_df.loc[summary_df["product_x"] == code, "평균별점"] = round(rating_val, 2)

    summary_df = summary_df.sort_values("리뷰수", ascending=False).reset_index(drop=True)

    total_cnt = int(summary_df["리뷰수"].sum())
    top_df = summary_df.head(10).reset_index(drop=True)
    short_msg = (message[:30] + "...") if len(message) > 30 else message
    title_text = (
        f"상품별 리뷰 건수 현황 (총 {total_cnt:,}건 | {short_msg})"
        if short_msg
        else f"상품별 리뷰 건수 현황 (총 {total_cnt:,}건)"
    )
    return summary_df, top_df, title_text


def draw_summary_figure(fig, top_df: pd.DataFrame, title_text: str, kr_fp=None):
    """전달된 Matplotlib Figure에 seaborn 막대 그래프(별점별 또는 상품별)를 그립니다."""
    fig.clear()
    fig.patch.set_facecolor("white")
    ax = fig.add_subplot(111)

    if top_df.empty:
        ax.text(0.5, 0.5, "시각화할 리뷰 데이터가 없습니다.", ha="center", va="center", fontsize=13, fontproperties=kr_fp)
        ax.axis("off")
        fig.tight_layout()
        return

    is_rating_chart = "별점" in top_df.columns
    is_keyword_chart = "키워드" in top_df.columns
    if is_keyword_chart:
        y_col = "키워드"
        x_col = "언급횟수"
        x_label = "언급 횟수 (회)"
        palette = "crest_r"
    elif is_rating_chart:
        y_col = "별점"
        x_col = "리뷰수"
        x_label = "리뷰 수 (건)"
        palette = ["#16a34a", "#22c55e", "#eab308", "#f97316", "#ef4444"]
    else:
        y_col = "상품명"
        x_col = "리뷰수"
        x_label = "리뷰 수 (건)"
        palette = "viridis"

    y_labels = top_df[y_col].tolist()

    sns.barplot(
        data=top_df,
        x=x_col,
        y=y_col,
        order=y_labels,
        hue=y_col,
        hue_order=y_labels,
        palette=palette,
        legend=False,
        ax=ax,
    )
    ax.set_title(title_text, fontsize=15, fontweight="bold", pad=14, fontproperties=kr_fp)
    ax.set_xlabel(x_label, fontsize=12, fontweight="bold", fontproperties=kr_fp)
    ax.set_ylabel("")
    ax.tick_params(axis="x", labelsize=11)
    ax.tick_params(axis="y", labelsize=11)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    sns.despine(ax=ax, top=True, right=True)

    max_cnt = float(top_df[x_col].max()) if len(top_df) else 1.0
    safe_max = max_cnt if max_cnt > 0 else 1.0
    ax.set_xlim(0, safe_max * 1.28)

    for p, (_, r) in zip([b for b in ax.patches if isinstance(b, plt.Rectangle)], top_df.iterrows()):
        w = p.get_width()
        yc = p.get_y() + p.get_height() / 2
        if is_keyword_chart:
            label_txt = f"{int(r['언급횟수']):,}회 ({r['비율(%)']:.1f}%)"
        elif is_rating_chart:
            label_txt = f"{int(r['리뷰수']):,}건 ({r['비율(%)']:.1f}%)"
        else:
            label_txt = f"{int(r['리뷰수']):,}건 (★ {r['평균별점']})"
        ax.text(
            w + safe_max * 0.02,
            yc,
            label_txt,
            va="center",
            ha="left",
            fontsize=11,
            fontweight="bold",
            color="#1e293b",
            fontproperties=kr_fp,
        )

    if kr_fp is not None:
        for lbl in ax.get_yticklabels():
            lbl.set_fontproperties(kr_fp)

    fig.tight_layout()


def main():
    from gui import run_gui

    run_gui()


if __name__ == "__main__":
    main()
