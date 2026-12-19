<div align="center">

<img src="icon.png" alt="Review Analyzer Icon" width="96" height="96" />

# 🛍️ Agent-Control-NEON-DB
### 쇼핑몰 리뷰 분석 AI 에이전트 (Neon PostgreSQL + Gemini Function Calling + PyQt6)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Google Gemini](https://img.shields.io/badge/Google%20Gemini-Function%20Calling-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev/)
[![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-00E599?style=for-the-badge&logo=postgresql&logoColor=black)](https://neon.tech/)
[![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52?style=for-the-badge&logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/)
[![Seaborn & Pandas](https://img.shields.io/badge/Viz-Seaborn%20%26%20Pandas-150458?style=for-the-badge&logo=pandas&logoColor=white)](https://seaborn.pydata.org/)

**자연어 질문만으로 Neon PostgreSQL의 쇼핑몰 상품·카테고리·리뷰 데이터를 실시간 조회하고,**  
**AI 분석 리포트와 Seaborn 차트·Pandas 통계 테이블을 한 화면에 제공하는 데스크톱 AI 에이전트입니다.**

</div>

---

## ✨ 주요 기능 (Key Features)

1. **자연어 기반 DB 자율 조회 (Gemini Function Calling)**
   - 사용자의 자유로운 질문을 LLM이 해석하여 `select_product`, `select_review`, `select_category` 도구를 스스로 호출합니다.
   - 다중 턴 대화 컨텍스트를 유지하며, 조건 조회 결과가 없을 경우 전체 조회 또는 `LIKE` 조건으로 자동 재탐색합니다.
2. **모델 자동 전환 및 컨텍스트 최적화 (Resilient LLM Pipeline)**
   - API 할당량 초과(429), 일시적 장애(500/503) 등 발생 시 `.env`에 설정된 다중 Gemini 모델 리스트(`GEMINI_API_MODELS`)로 자동 폴백(Fallback)합니다.
   - 대용량 도구 응답은 핵심 통계(`rating_counts`, `product_counts`, `classfy_counts`)를 보존한 채 자동 요약·압축하여 토큰 한도 초과를 방지합니다.
3. **4단 통합 PyQt6 데스크톱 GUI (`gui.py`)**
   - **1. 입력창**: 자연어 질의 입력 및 대화 초기화
   - **2. 출력창**: AI 에이전트의 최종 분석 리포트 출력
   - **3. 시각화 결과창**: 질문 유형에 맞춘 **Seaborn 수평 막대 그래프**(상품별 리뷰수 / 별점별 분포 / 키워드별 언급 빈도) + **Pandas 기반 정렬 테이블**
   - **4. 로그창**: 백그라운드 스레드(`QThread`)에서 발생하는 도구 호출, 모델 전환, 실행 시간을 실시간 표시 및 `logs/review_agent.log` 파일 기록
4. **Windows 실행 파일(`.exe`) 패키징 지원**
   - `ReviewAnalyzer.spec`을 통해 PyInstaller 단일 실행 파일 빌드를 지원합니다.

---

## 🏗️ 시스템 아키텍처 (Architecture)

```mermaid
flowchart LR
    User["👤 사용자 (PyQt6 GUI)"] -->|"자연어 질문"| Worker["⚙️ QueryWorker (QThread)"]
    Worker -->|"send_message()"| Agent["🤖 Gemini Agent (google-genai)"]
    Agent <-->|"Function Calling (SQL WHERE)"| Tools["🛠️ DB Tools (select_product / review / category)"]
    Tools <-->|"psycopg3"| Neon[("🐘 Neon PostgreSQL")]
    Agent -->|"최종 분석 텍스트"| Worker
    Worker -->|"prepare_review_summary()"| Viz["📊 Pandas & Seaborn"]
    Viz -->|"그래프 + 통계 표"| User
    Worker -->|"실시간 로그"| Log["📝 logs/review_agent.log"]
```

---

## 🗄️ 데이터베이스 스키마 (Neon PostgreSQL)

| 테이블명 | 주요 컬럼 | 설명 |
| :--- | :--- | :--- |
| **`product_code`** | `code`, `product`, `category_code`, `gender`, `season` | 상품 코드, 상품명, 카테고리 번호, 성별(`남성`, `여성`, `남녀공용`), 추천 계절 |
| **`reviews`** | `review_code`, `product`, `review_id`, `buy_option`, `rating`, `review`, `written_on`, `classfy` | 리뷰 코드, 상품 코드, 작성자, 구매 옵션, 별점, 리뷰 본문, 작성일, 11개 속성 분류 |
| **`category`** | `category_code`, `category_name`, `category_type`, `b_cat`, `c_cat` | 카테고리 번호, 의류 종류명, 대/중/소분류 구분 |

> **리뷰 속성 분류 (`classfy`) 11개 키워드**:  
> `옷감·소재` · `사이즈·핏` · `착용감` · `활동성` · `색감·색상` · `디자인` · `마감·품질` · `가격` · `배송` · `반품·환불` · `기타`

---

## 📂 프로젝트 구조 (Project Structure)

```text
team_project-program/
├── main.py                  # 백엔드 에이전트, Neon DB 도구, 컨텍스트 관리, 데이터 요약 및 Seaborn 시각화
├── gui.py                   # PyQt6 데스크톱 GUI (입력창 / 출력창 / 시각화창 / 로그창)
├── requirements.txt         # Python 의존성 패키지 목록
├── .env.example             # 환경변수 설정 템플릿
├── ReviewAnalyzer.spec      # PyInstaller Windows EXE 빌드 설정 파일
├── icon.png                 # 애플리케이션 아이콘
├── docs/                    # 프로젝트 문서 및 테스트 질문지
│   ├── 문제점 체크리스트.md
│   └── 쇼핑몰 LLM 에이전트 질문_김상훈.txt
└── .gitignore               # Git 추적 제외 목록 (.env, .venv, build, dist 등)
```

---

## 🚀 시작하기 (Getting Started)

### 1. 저장소 클론 및 가상환경 설정

```bash
git clone https://github.com/oransee1/Agent-Control-NEON-DB.git
cd Agent-Control-NEON-DB

python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

### 2. 의존성 설치

```bash
pip install -r requirements.txt
```

### 3. 환경변수 설정 (`.env`)

`.env.example`을 복사하여 `.env` 파일을 생성하고, 본인의 Neon PostgreSQL 연결 문자열과 Gemini API 키를 입력합니다.

```env
POST_TEAM_URL=postgresql://<user>:<password>@<neon-host>/<dbname>?sslmode=require
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_API_MODEL=gemini-3.5-flash-lite
GEMINI_API_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash,gemini-3.7-flash,gemini-3.5-flash,gemini-3.8-flash,gemini-4-hydrogen
```

### 4. 애플리케이션 실행

```bash
# PyQt6 GUI 실행 (권장)
python gui.py
```

---

## 📦 Windows EXE 빌드 (선택 사항)

PyInstaller가 설치된 환경에서 아래 명령어로 독립 실행 파일을 빌드할 수 있습니다.

```bash
pip install pyinstaller
pyinstaller ReviewAnalyzer.spec
```

빌드가 완료되면 `dist/ReviewAnalyzer.exe` 파일이 생성됩니다.

---

## 💡 질문 예시 (Example Prompts)

- `"폴로 맨투맨과 뉴발란스 740 리뷰 비교해줘"`
- `"남녀공용 아우터 중 별점이 높고 착용감 리뷰가 좋은 상품 추천해줘"`
- `"배송 관련 불만 리뷰가 많은 상품 순위와 비율을 정리해줘"`
- `"전체 리뷰의 별점별 분포와 주요 키워드 언급 횟수를 알려줘"`

---

## 🛠️ 기술 스택 (Tech Stack)

- **Language**: Python 3.10+
- **LLM & Agent**: Google GenAI SDK (`google-genai`), Function Calling
- **Database**: Neon Serverless PostgreSQL (`psycopg[binary]`)
- **GUI**: PyQt6 (`QThread` 비동기 처리, `FigureCanvasQTAgg` 임베디드 차트)
- **Data & Visualization**: Pandas, Seaborn, Matplotlib (한글 폰트 자동 탐지)
- **Config & Packaging**: `python-dotenv`, PyInstaller

---

## 🧠 Understand-Anything (코드베이스 지식 그래프)

이 저장소는 **[Understand-Anything](https://github.com/KnowifyLab/Understand-Anything)** 을 통해 코드베이스의 파일·클래스·함수·의존성과 아키텍처 레이어를 인터랙티브 지식 그래프(`.ua/knowledge-graph.json`)로 시각화할 수 있도록 구성되어 있습니다.

<div align="center">
  <img src="docs/understand-anything-dashboard.jpg" alt="Understand-Anything Knowledge Graph Dashboard" width="850" />
</div>

### 아키텍처 레이어 & Project Tour (4 Steps)

- **레이어 구성 (4 Layers / 30 Nodes / 42 Edges)**
  - `UI / 프레젠테이션`: PyQt6 4단 데스크톱 GUI 및 비동기 `QThread` 워커 (`gui.py`)
  - `AI 에이전트 / 백엔드`: Gemini Function Calling 루프, 모델 폴백, 컨텍스트 압축 및 Neon DB 도구 (`main.py`)
  - `데이터 요약 / 시각화`: Pandas 요약 DataFrame 생성 및 Seaborn/Matplotlib 한글 차트 렌더링 (`main.py`)
  - `설정 / 빌드 / 문서`: 환경변수 템플릿, 의존성, PyInstaller 빌드 설정 및 프로젝트 문서
- **Project Tour**:
  1. `애플리케이션 시작점 (gui.py)`
  2. `비동기 질의 처리 (QueryWorker)`
  3. `Gemini Function Calling 에이전트`
  4. `데이터 요약 및 Seaborn 시각화`

### 1. 설치 (Windows PowerShell)

```powershell
# Antigravity / Gemini CLI 등 사용 중인 플랫폼에 맞게 설치
iwr -useb https://raw.githubusercontent.com/KnowifyLab/Understand-Anything/main/install.ps1 | iex
```

### 2. 코드베이스 분석 및 대시보드 실행

AI 에이전트 CLI/IDE에서 아래 명령을 순서대로 실행합니다.

```text
# 1) 코드베이스 분석 및 .ua/knowledge-graph.json 생성 (한국어 출력)
/understand --language ko

# 2) 인터랙티브 지식 그래프 웹 대시보드 실행
/understand-dashboard
```

> **참고**: 저장소에 `.ua/knowledge-graph.json`이 이미 포함되어 있으므로, 별도의 LLM 분석 없이도 대시보드(`GRAPH_DIR=.`)를 통해 바로 아키텍처, 레이어, 가이드 투어를 탐색할 수 있습니다.
