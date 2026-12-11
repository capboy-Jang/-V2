import hmac
import io
import json
import os
import re
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

import qrcode
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageOps

import store
from history import nearby


ROOT = Path(__file__).resolve().parent
MAP = components.declare_component("pine_report_map", path=str(ROOT / "map"))
SYMPTOMS = [
    ("솔잎이 붉게 변해 처짐", "솔잎 전체가 적갈색으로 변하고 가지 끝에서 아래로 처지는지 살펴보세요."),
    ("아래 잎부터 급격히 고사", "아래쪽 잎부터 붉게 변하며 주변 소나무보다 빠르게 마르는지 살펴보세요."),
    ("마른 잎이 가지에 붙어있음", "갈색으로 마른 솔잎이 가지 끝에 남아 있는지 확인하세요."),
    ("껍질에 송진이 나오지 않음", "이미 드러난 상처 부위가 마르고 송진이 보이지 않는지 살펴보세요."),
    ("줄기에 둥근 벌레 구멍", "줄기에 둥근 구멍이 있는지, 주변에 톱밥 같은 가루가 있는지 살펴보세요."),
]
STAGES = ["신고 접수 완료", "담당 직원 배정 및 출동", "현장 확인 및 정밀 진단", "방제 조치 완료 및 알림"]


def design_photos():
    design = ROOT.parent / "ui_Design" / "2" / "code.html"
    if not design.is_file():
        return {}
    html = design.read_text(encoding="utf-8")
    photos = {}
    for number, card in re.findall(r'<article data-symptom-card="([1-5])"[^>]*>(.*?)</article>', html, re.S):
        image = re.search(r'<img src="(https://[^"]+)"', card)
        if image:
            photos[int(number)] = image.group(1)
    return photos


def load_photos(files):
    photos = []
    for upload in files:
        if upload.size > 10 * 1024 * 1024:
            raise ValueError("사진 한 장당 최대 10MB까지 첨부할 수 있습니다.")
        try:
            with Image.open(upload) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((1800, 1800))
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=86)
                photos.append(buffer.getvalue())
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise ValueError("읽을 수 없는 이미지가 있습니다. 사진을 다시 첨부해 주세요.") from error
    return photos


def open_report(token):
    st.query_params.clear()
    st.query_params["id"] = token
    st.rerun()


def new_report():
    for key in list(st.session_state):
        if key.startswith("draft_"):
            del st.session_state[key]
    st.query_params.clear()
    st.rerun()


def location():
    selected = st.session_state.get("draft_selected")
    st.subheader("발견 위치")
    st.write("현재 위치를 찾거나 지도에서 발견 지점을 눌러 주세요.")
    if selected:
        try:
            state, period, rows = nearby(selected["lat"], selected["lon"])
        except sqlite3.Error:
            state, period, rows = "failed", None, []
    else:
        state, period, rows = None, None, []
    response = MAP(selected=selected, points=rows[:500], key="draft_map")
    if response and response != st.session_state.get("draft_last_map"):
        st.session_state["draft_last_map"] = response
        st.session_state["draft_selected"] = {
            key: response[key] for key in ("lat", "lon", "accuracy")
        }
        st.rerun()
    with st.expander("좌표 직접 입력"):
        with st.form("draft_manual"):
            left, right = st.columns(2)
            lat = left.number_input("위도", min_value=-90.0, max_value=90.0, value=None, format="%.6f")
            lon = right.number_input("경도", min_value=-180.0, max_value=180.0, value=None, format="%.6f")
            if st.form_submit_button("이 좌표 사용"):
                if lat is None or lon is None:
                    st.warning("위도와 경도를 모두 입력해 주세요.")
                else:
                    st.session_state["draft_selected"] = dict(lat=lat, lon=lon, accuracy=None)
                    st.rerun()
    if selected:
        label = f'{selected["lat"]:.6f}, {selected["lon"]:.6f}'
        if selected.get("accuracy") is not None:
            label += f' · GPS 정확도 ±{selected["accuracy"]:.0f}m'
        st.caption(label)
        if state == "unavailable":
            st.info("주변 감염목 이력 데이터가 아직 제공되지 않습니다.")
        elif state == "failed":
            st.warning("주변 감염목 이력을 조회하지 못했습니다. 신고는 계속할 수 있습니다.")
        else:
            if period and period[0]:
                st.caption(f"산림청 조사 자료 · {period[0]} ~ {period[1]}")
            if not rows:
                st.info("제공 자료에서 반경 2km 내 감염목 기록 없음")
            else:
                st.warning(f"반경 2km 내 등록 이력 {len(rows):,}건 · 가장 가까운 기록 {rows[0]['meters']:,.0f}m")
                with st.expander("주변 감염목 기록"):
                    st.dataframe([
                        {"조사일자": row["survey"] or "확인 불가", "거리(m)": round(row["meters"]),
                         "방제 완료 여부": row["treatment"]} for row in rows
                    ], hide_index=True)
    return selected


def write_report():
    st.markdown('<div class="hero"><p>소나무재선충병 현장 신고</p><h1>의심되는 소나무를<br>발견하셨나요?</h1><p>증상과 발견 위치를 확인하고 현장에서 신고해 주세요.</p></div>', unsafe_allow_html=True)
    st.subheader("5대 증상 확인")
    photos = design_photos()
    symptoms = []
    for index, (title, description) in enumerate(SYMPTOMS, 1):
        with st.container(border=True):
            if st.checkbox(f"{index}. {title}", key=f"draft_symptom_{index}"):
                symptoms.append(index)
            with st.expander("특징과 비교 사진" if index in photos else "특징과 구별 팁"):
                st.write(description)
                if index in photos:
                    st.image(photos[index], caption=title)
    if len(symptoms) >= 3:
        st.warning(f"{len(symptoms)} / 5 선택 · 재선충 의심 높음")
    elif symptoms:
        st.info(f"{len(symptoms)} / 5 선택 · 관찰 필요")
    else:
        st.caption("증상을 1개 이상 선택해 주세요.")
    selected = location()
    address = st.text_input("발견 주소 또는 장소명 (선택)", key="draft_address", max_chars=200)
    memo = st.text_input("상세 위치 메모 (선택)", key="draft_memo", max_chars=300)
    st.subheader("현장 정보")
    uploads = st.file_uploader("현장 사진 · 최대 3장, 각 10MB", type=["jpg", "jpeg", "png", "webp"],
                               accept_multiple_files=True, key="draft_photos")
    invalid_photos = len(uploads) > 3
    photo_bytes = []
    if invalid_photos:
        st.error("사진은 최대 3장까지 첨부할 수 있습니다. 초과한 사진을 목록에서 삭제해 주세요.")
    elif uploads:
        st.caption(f"{len(uploads)} / 3장")
        try:
            photo_bytes = load_photos(uploads)
        except ValueError as error:
            invalid_photos = True
            st.error(str(error))
        else:
            for column, image in zip(st.columns(len(photo_bytes)), photo_bytes):
                column.image(image)
    count = st.radio("피해 의심 나무 수", ["1그루", "2~5그루", "6그루 이상"], horizontal=True, key="draft_count")
    notes = st.text_area("현장 관찰 내용 (선택)", key="draft_notes", max_chars=1000)
    phone = st.text_input("처리 결과 안내 연락처 (선택)", key="draft_phone", max_chars=40)
    st.caption("연락처를 비워도 익명으로 신고할 수 있습니다.")
    label = "긴급 의심목 신고하기" if len(symptoms) >= 3 else "의심목 바로 신고하기"
    if st.button(label, type="primary", width="stretch", disabled=not symptoms or invalid_photos):
        if selected is None:
            st.error("지도에서 발견 위치를 지정해 주세요.")
            return
        if "draft_token" not in st.session_state:
            st.session_state["draft_token"] = secrets.token_urlsafe(32)
        token = st.session_state["draft_token"]
        try:
            store.submit(token, dict(symptoms=symptoms, **selected, address=address, memo=memo,
                                     count=count, notes=notes, phone=phone), photo_bytes)
        except ValueError as error:
            st.error(str(error))
            return
        except sqlite3.Error:
            st.error("신고를 저장하지 못했습니다. 입력 내용을 확인하고 다시 시도해 주세요.")
            return
        open_report(token)


def status_page(token):
    report = store.lookup(token)
    st.title("신고 완료 및 처리 현황")
    if not report:
        st.warning("접수 링크를 확인해 주세요.")
    else:
        details = json.loads(report["details"])
        stage = report["stage"]
        st.success(f"접수번호 {report['number']} · {STAGES[stage - 1]}")
        st.caption(f"접수일시 · {report['created'].replace('T', ' ')}")
        if report["department"] or report["assignee"]:
            st.write(" · ".join(value for value in (report["department"], report["assignee"]) if value))
        if report["dispatch"]:
            st.write(f"출동 정보 · {report['dispatch']}")
        st.subheader("처리 진행 단계")
        for index, title in enumerate(STAGES, 1):
            state = "완료" if index < stage or stage == 4 or index == 1 else ("진행 중" if index == stage else "대기")
            with st.container(border=True):
                st.write(f"**{index}. {title}** · {state}")
        if report["result"]:
            st.write(report["result"])
        st.subheader("접수된 신고 내용")
        if details["address"]:
            st.text(details["address"])
        st.text(f'{details["lat"]:.6f}, {details["lon"]:.6f}')
        st.write(f'{details["count"]} · 현장 사진 {len(store.report_photos(report["number"]))}장')
        for symptom in details["symptoms"]:
            st.write(f"✓ {SYMPTOMS[symptom - 1][0]}")
        if st.button("상태 갱신"):
            st.rerun()
    if st.button("새로운 피해목 신고하기", type="primary"):
        new_report()


def admin_page():
    st.title("담당자 신고 관리")
    password = os.environ.get("PINE_ADMIN_PASSWORD")
    if not password:
        st.info("서버에서 담당자 비밀번호를 설정하면 신고 관리 화면을 사용할 수 있습니다.")
        return
    if not st.session_state.get("admin_authenticated"):
        with st.form("admin_login"):
            candidate = st.text_input("담당자 비밀번호", type="password")
            if st.form_submit_button("로그인"):
                if hmac.compare_digest(candidate.encode(), password.encode()):
                    st.session_state["admin_authenticated"] = True
                    st.rerun()
                st.error("비밀번호를 확인해 주세요.")
        return
    if st.button("로그아웃"):
        st.session_state.pop("admin_authenticated", None)
        st.rerun()
    reports = store.report_list()
    if not reports:
        st.info("등록된 신고가 없습니다.")
        return
    options = {report["number"]: report for report in reports}
    number = st.selectbox("접수번호", list(options))
    report = options[number]
    details = json.loads(report["details"])
    for label, value in (
        ("주소", details["address"]), ("상세 위치", details["memo"]), ("나무 수", details["count"]),
        ("현장 관찰 내용", details["notes"]), ("제보자 연락처", details["phone"]),
        ("발견 좌표", f'{details["lat"]:.6f}, {details["lon"]:.6f}'),
        ("증상", ", ".join(SYMPTOMS[item - 1][0] for item in details["symptoms"])),
    ):
        if value:
            st.text(f"{label} · {value}")
    for image in store.report_photos(number):
        st.image(image, width=240)
    with st.form(f"status_{number}"):
        stage = st.selectbox("처리 단계", range(1, 5), index=report["stage"] - 1, format_func=lambda i: STAGES[i - 1])
        department = st.text_input("담당 부서", report["department"], max_chars=100)
        assignee = st.text_input("담당자", report["assignee"], max_chars=100)
        dispatch = st.text_input("출동 정보", report["dispatch"], max_chars=120)
        result = st.text_area("시민 공개 처리 결과", report["result"], max_chars=1000)
        if st.form_submit_button("처리 상태 저장", type="primary"):
            store.update(number, stage, department, assignee, dispatch, result,
                         os.environ.get("PINE_ADMIN_NAME", "관리 계정"))
            st.success("처리 상태를 저장했습니다.")


def qr_page():
    st.title("현장 신고 QR")
    default = os.environ.get("PINE_PUBLIC_URL", "http://localhost:8501")
    url = st.text_input("신고 사이트 주소", default).strip()
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc or len(url) > 500:
        st.warning("올바른 신고 사이트 주소를 입력해 주세요.")
        return
    if parts.hostname in {"localhost", "127.0.0.1", "::1"}:
        st.info("다른 기기의 카메라로 접속하려면 외부 접근이 가능한 배포 주소를 입력하세요.")
    image = io.BytesIO()
    qrcode.make(url).save(image, format="PNG")
    st.image(image.getvalue(), width=240)
    st.download_button("QR 이미지 다운로드", image.getvalue(), "pine-guardian-qr.png", "image/png")


st.set_page_config(page_title="소나무 지킴이", page_icon="🌲", layout="centered")
st.markdown("""
<style>
  [data-testid="stAppViewContainer"]{background:#f4f7f3}
  .stMainBlockContainer{max-width:790px;padding-top:2.6rem}
  h1,h2,h3{letter-spacing:-.035em;color:#17392a}
  .hero{margin:1rem 0 1.5rem;padding:2rem;background:#193f32;border-radius:20px;color:#f2f7ee}
  .hero h1{color:#fff;margin:0;font-size:clamp(2rem,7vw,3.4rem);line-height:1.13}
  .hero p{color:#dcece0;margin:.75rem 0}
  div[data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border-radius:12px}
</style>
""", unsafe_allow_html=True)
st.markdown("**🌲 소나무 지킴이**")
st.markdown("[현장 신고](./)　 [현장 신고 QR](?view=qr)　 [담당자](?view=admin)")
view = st.query_params.get("view")
token = st.query_params.get("id")
if token:
    status_page(token)
elif view == "admin":
    admin_page()
elif view == "qr":
    qr_page()
else:
    write_report()
