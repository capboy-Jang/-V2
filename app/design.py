"""Browser-side behavior for the supplied designs, executed by Brython."""
import json

from browser import ajax, document, window


def by_id(name):
    return document.getElementById(name)


def set_text(name, value):
    by_id(name).textContent = value


def coordinates(point):
    return f'{point["lat"]:.6f}°, {point["lon"]:.6f}°'


def js_object(**values):
    return window.JSON.parse(json.dumps(values))


def request(url, callback, payload=None):
    call = ajax.Ajax()

    def complete(response):
        try:
            data = json.loads(response.text)
        except (ValueError, TypeError):
            data = {"error": "서버 응답을 확인하지 못했습니다."}
        callback(response.status, data)

    call.bind("complete", complete)
    call.open("GET" if payload is None else "POST", url, True)
    if payload is None:
        call.send()
    else:
        call.set_header("Content-Type", "application/json")
        call.send(json.dumps(payload, ensure_ascii=False))


class ReportPage:
    def __init__(self):
        self.point = self.gps = self.map = self.marker = self.circle = self.records = None
        self.version = 0
        self.tree = "1그루"
        self.photos = []
        random_bytes = window.Uint8Array.new(32)
        window.crypto.getRandomValues(random_bytes)
        self.token = "".join(f"{random_bytes[i]:02x}" for i in range(32))
        self.submit = by_id("submit-report-btn")
        self.location_box = by_id("gps-map-container")
        self.recenter = by_id("recenter-map-btn")
        self.scale = self.location_box.querySelector(':scope > span[data-design-text-token="label-sm"]')
        self.badge = by_id("location-heading").parentElement.querySelector('[role="status"]')
        self.configure_location()
        self.configure_photos()
        for button in document.querySelectorAll("[data-tree-count]"):
            button.bind("click", self.select_tree)
        self.message = document.createElement("p")
        self.message.setAttribute("role", "status")
        self.message.className = "font-label text-label-sm text-light-secondary"
        by_id("reporter-phone").closest("article").after(self.message)
        self.submit.bind("click", self.send_report)
        nav = document.createElement("div")
        nav.className = "flex gap-4 text-label-sm font-label text-light-primary"
        nav.innerHTML = '<a href="/qr">현장 신고 QR</a><a href="/admin">담당자</a>'
        document.querySelector("main").prepend(nav)

    def configure_location(self):
        by_id("map-pin-wrapper").hidden = True
        by_id("outbreak-pins").replaceChildren()
        by_id("csv-file-input").closest("label").hidden = True
        document.querySelector('[aria-label="테스트 위치 전환"]').hidden = True
        by_id("nearby-list").replaceChildren()
        self.scale.textContent = "반경 2km"
        if self.badge is not None:
            self.badge.lastElementChild.textContent = "위치 대기"
        for element, text in {
            "csv-filename": "산림청 감염목 이력",
            "csv-row-count": "",
            "gps-address": "신고 위치를 지정해 주세요",
            "gps-subaddress": "현재 위치를 찾거나 지도를 누르세요.",
            "gps-coords": "좌표 미지정",
            "verdict-eyebrow": "산림청 · 반경 2km",
            "verdict-heading": "발견 위치를 먼저 지정해 주세요",
            "verdict-desc": "지도를 눌러 신고 핀을 옮길 수 있습니다.",
        }.items():
            set_text(element, text)
        if hasattr(window, "L"):
            tile_box = document.createElement("div")
            tile_box.id = "live-report-map"
            tile_box.className = "absolute inset-0"
            self.location_box.querySelector("img").hidden = True
            self.location_box.append(tile_box, self.scale, self.recenter)
            self.location_box.style.isolation = "isolate"
            self.scale.style.zIndex = self.recenter.style.zIndex = "1000"
            self.map = window.L.map(tile_box.id)
            self.map.setView([36.6, 127.8], 7)
            window.L.tileLayer(
                "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                js_object(maxZoom=19, attribution="© OpenStreetMap contributors"),
            ).addTo(self.map)
            self.records = window.L.layerGroup().addTo(self.map)
            self.map.on("click", self.map_click)
        manual = document.createElement("details")
        manual.className = "text-label-sm"
        manual.innerHTML = (
            '<summary class="cursor-pointer">좌표 직접 입력</summary>'
            '<div class="flex flex-wrap gap-2 pt-2">'
            '<input aria-label="위도" placeholder="위도" type="number" step="any" class="w-24 rounded">'
            '<input aria-label="경도" placeholder="경도" type="number" step="any" class="w-24 rounded">'
            '<button type="button" class="rounded border px-2">적용</button></div>'
        )
        self.location_box.parentElement.after(manual)

        def apply_coordinates(event):
            try:
                lat, lon = (float(field.value) for field in manual.querySelectorAll("input"))
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
            except ValueError:
                set_text("gps-subaddress", "위도와 경도를 확인해 주세요.")
                return
            self.center({"lat": lat, "lon": lon})

        manual.querySelector("button").bind("click", apply_coordinates)
        by_id("refresh-gps-btn").bind("click", self.locate)
        self.recenter.bind("click", self.return_to_gps)

    def map_click(self, event):
        self.choose({"lat": event.latlng.lat, "lon": event.latlng.lng})

    def center(self, point):
        if self.map is not None:
            self.map.setView([point["lat"], point["lon"]], 15)
        self.choose(point)

    def return_to_gps(self, event):
        if self.gps is None:
            self.locate(event)
        else:
            self.center(self.gps)

    def locate(self, event):
        def failed(error=None):
            set_text("gps-subaddress", "현재 위치를 가져오지 못했습니다. 지도 또는 좌표를 이용하세요.")

        def located(position):
            coords = position.coords
            self.gps = {"lat": coords.latitude, "lon": coords.longitude, "accuracy": coords.accuracy}
            self.center(self.gps)

        if hasattr(window.navigator, "geolocation"):
            window.navigator.geolocation.getCurrentPosition(located, failed, js_object(timeout=10000))
        else:
            failed()

    def choose(self, point):
        self.point = point
        self.version += 1
        version = self.version
        accuracy = point.get("accuracy")
        set_text("gps-address", "신고 위치")
        set_text("gps-subaddress", f"GPS 정확도 ±{round(accuracy)}m" if accuracy is not None else "지도 또는 좌표에서 지정됨")
        set_text("gps-coords", coordinates(point))
        self.scale.textContent = f"반경 2km · ±{round(accuracy)}m" if accuracy is not None else "반경 2km"
        if self.badge is not None:
            self.badge.lastElementChild.textContent = "GPS 입력됨" if accuracy is not None else "위치 지정됨"
        if self.map is not None:
            if self.marker is not None:
                self.marker.remove()
                self.circle.remove()
            self.records.clearLayers()
            position = [point["lat"], point["lon"]]
            self.marker = window.L.marker(position).addTo(self.map)
            self.circle = window.L.circle(position, js_object(radius=2000, color="#216449", interactive=False)).addTo(self.map)
        by_id("nearby-list").replaceChildren()
        set_text("csv-row-count", "")
        set_text("verdict-heading", "주변 감염목 이력 조회 중")
        set_text("verdict-desc", "")

        def show_history(status, data):
            if version != self.version:
                return
            if data.get("state") != "ok":
                title = "감염목 이력 데이터 미제공" if data.get("state") == "unavailable" else "이력 조회에 실패했습니다"
                set_text("verdict-heading", title)
                set_text("verdict-desc", "발견 위치를 확인한 뒤 신고를 계속할 수 있습니다.")
                return
            total, rows = data["total"], data["rows"]
            set_text("csv-row-count", " ~ ".join(value for value in data["period"] if value))
            set_text("verdict-heading", f"반경 2km 내 {total}건 발생 이력" if total else "반경 2km 내 등록 이력 없음")
            note = f'가장 가까운 등록 위치까지 {round(rows[0]["meters"])}m' if total else "증상이 보이면 현장 신고를 계속해 주세요."
            set_text("verdict-desc", note)
            for row in rows[:20]:
                item = document.createElement("p")
                item.className = "font-label text-label-sm"
                item.textContent = f'{row["survey"] or "조사일 미확인"} · {round(row["meters"])}m · {row["treatment"]}'
                by_id("nearby-list").append(item)
            if self.records is not None:
                for row in rows:
                    window.L.circleMarker([row["lat"], row["lon"]], js_object(radius=4, color="#a5591e")).addTo(self.records)

        request(f'/api/history?lat={point["lat"]}&lon={point["lon"]}', show_history)

    def select_tree(self, event):
        self.tree = event.currentTarget.getAttribute("data-tree-count")
        for button in document.querySelectorAll("[data-tree-count]"):
            active = button.getAttribute("data-tree-count") == self.tree
            button.setAttribute("aria-checked", "true" if active else "false")
            button.classList.toggle("bg-light-primary", active)
            button.classList.toggle("text-light-on-primary", active)
            button.classList.toggle("bg-light-surface-container-lowest", not active)
            button.classList.toggle("text-light-on-surface", not active)

    def configure_photos(self):
        self.photo_input = by_id("photo-input")
        self.grid = by_id("photo-grid")
        self.add = self.photo_input.parentElement
        self.preview = self.grid.querySelector("[data-photo-slot]").cloneNode(True)
        self.empty = self.grid.lastElementChild.cloneNode(True)
        self.photo_input.bind("change", self.attach_photos)
        self.render_photos()

    def attach_photos(self, event):
        files = list(self.photo_input.files)
        accepted = [file for file in files if file.type.startswith("image/") and file.size <= 3 * 1024 * 1024]
        accepted = accepted[:3 - len(self.photos)]
        self.photos.extend((file, window.URL.createObjectURL(file)) for file in accepted)
        rejected = len(files) != len(accepted)
        set_text("photo-status", "사진은 최대 3장, 각 3MB까지 첨부할 수 있습니다." if rejected else "")
        by_id("photo-status").classList.toggle("hidden", not rejected)
        self.photo_input.value = ""
        self.render_photos()

    def render_photos(self):
        self.grid.replaceChildren()
        for index, (_, url) in enumerate(self.photos):
            card = self.preview.cloneNode(True)
            card.querySelector("img").src = url
            button = card.querySelector("button")
            button.setAttribute("aria-label", f"첨부 사진 {index + 1} 삭제")

            def remove(event, position=index):
                _, old_url = self.photos.pop(position)
                window.URL.revokeObjectURL(old_url)
                self.render_photos()

            button.bind("click", remove)
            self.grid.append(card)
        if len(self.photos) < 3:
            self.grid.append(self.add)
        for index in range(self.grid.children.length, 3):
            empty = self.empty.cloneNode(True)
            empty.lastElementChild.textContent = f"선택 {index + 1}"
            self.grid.append(empty)
        set_text("photo-count-badge", f"{len(self.photos)} / 3장")

    def send_report(self, event):
        symptoms = [int(item.value) for item in document.querySelectorAll('input[name="symptom"]:checked')]
        if not symptoms:
            return
        if self.point is None:
            set_text("gps-subaddress", "먼저 신고 위치를 지정해 주세요.")
            by_id("location-heading").scrollIntoView(js_object(behavior="smooth"))
            return
        self.submit.disabled = True
        self.message.textContent = ""
        payload = dict(self.point, token=self.token, symptoms=symptoms, count=self.tree,
                       memo=by_id("location-memo").value, notes=by_id("field-notes").value,
                       phone=by_id("reporter-phone").value, photos=[])
        files = [file for file, _ in self.photos]

        def failed(message):
            self.message.textContent = message
            self.submit.disabled = not len(document.querySelectorAll('input[name="symptom"]:checked'))

        def saved(status, result):
            if status != 201:
                failed(result.get("error", "신고를 저장하지 못했습니다."))
                return
            modal = by_id("confirm-modal")
            modal.querySelector("p").textContent = "접수번호 " + result["number"]
            modal.querySelectorAll("p")[1].textContent = f"GPS 좌표와 선택한 증상 {len(symptoms)}개의 신고가 저장되었습니다."
            button = by_id("reset-report-btn")
            button.lastElementChild.textContent = "신고 처리 현황 보기"
            button.bind("click", lambda event: window.location.assign("/status?id=" + result["id"]))
            modal.classList.remove("hidden")
            button.focus()

        def read_next():
            index = len(payload["photos"])
            if index == len(files):
                request("/api/report", saved, payload)
                return
            reader = window.FileReader.new()

            def loaded(event):
                payload["photos"].append(event.target.result.split(",", 1)[1])
                read_next()

            reader.onload = loaded
            reader.onerror = lambda event: failed("첨부 사진을 읽지 못했습니다.")
            reader.readAsDataURL(files[index])

        read_next()


STAGES = ["신고 접수 완료", "담당 직원 배정 및 출동", "현장 확인 및 정밀 진단", "방제 조치 완료 및 알림"]
SYMPTOMS = ["솔잎이 붉게 변해 처짐", "아래 잎부터 급격히 고사", "마른 잎이 가지에 붙어있음",
            "껍질에 송진이 나오지 않음", "줄기에 둥근 벌레 구멍"]


def status_page():
    token = window.URLSearchParams.new(window.location.search).get("id") or ""
    query = "?id=" + window.encodeURIComponent(token)
    main = document.querySelector("main")
    summary = by_id("summary-heading").parentElement
    listing = summary.querySelector("ul")
    template = listing.firstElementChild.cloneNode(True)
    number = document.querySelector("header [data-design-text-token='mono-sm']")
    notice = document.createElement("p")
    notice.setAttribute("role", "status")
    main.before(notice)
    main.hidden = True
    number.textContent = ""

    def display(status, data):
        if status != 200:
            notice.textContent = data.get("error", "처리 현황을 불러오지 못했습니다.")
            return
        stage = data["stage"]
        number.textContent = data["number"]
        by_id("dispatch-badge").nextElementSibling.textContent = data["created"][:16].replace("T", " ")
        set_text("dispatch-badge-text", STAGES[stage - 1])
        set_text("dispatch-desc", data["result"] or "접수된 신고의 처리 상황을 확인할 수 있습니다.")
        by_id("ranger-eta").previousElementSibling.textContent = data["department"] or "관할 부서 배정 대기"
        dispatch = " · ".join(value for value in (data["assignee"], data["dispatch"]) if value)
        set_text("ranger-eta", dispatch or "등록된 담당자 정보가 없습니다.")
        set_text("step-progress-text", f"{stage} / 4단계")
        first = by_id("step2-title").parentElement.parentElement.parentElement.previousElementSibling
        labels = first.querySelectorAll("[data-design-text-token]")
        labels[1].textContent = data["created"][11:16] + " 완료"
        labels[2].textContent = f'신고 위치와 선택한 증상 {len(data["symptoms"])}개를 등록했습니다.'
        for step in range(2, 5):
            label = by_id(f"step{step}-status")
            completed, current = step < stage or stage == 4, step == stage and stage < 4
            color = "text-light-primary" if completed else "text-on-warning-container bg-warning-container px-2 py-0.5 rounded" if current else "text-light-outline"
            label.className = "font-label text-label-sm " + color
            label.textContent = "완료" if completed else "진행 중" if current else "대기"
            dot = by_id(f"step{step}-dot")
            for name in ("bg-warning-container", "text-on-warning-container", "border-warning"):
                dot.classList.toggle(name, current)
        set_text("step2-desc", "담당자 배정과 출동 정보를 확인할 수 있습니다." if stage >= 2 else "담당자 배정을 기다리고 있습니다.")
        image = summary.querySelector("img")
        if data["photos"]:
            image.src = "/api/photo" + query
        image.hidden = not data["photos"]
        labels = summary.querySelectorAll("article div.flex-1 > span")
        labels[0].textContent = data["address"] or "신고 위치"
        labels[1].textContent = coordinates(data)
        labels[2].textContent = f'피해 의심 나무: {data["count"]} · 현장 사진 {data["photos"]}장'
        listing.previousElementSibling.textContent = f'선택한 의심 증상 ({len(data["symptoms"])} / 5개)'
        listing.replaceChildren()
        for symptom in data["symptoms"]:
            item = template.cloneNode(True)
            item.lastElementChild.textContent = f"{symptom}. {SYMPTOMS[symptom - 1]}"
            listing.append(item)
        main.hidden = False
        notice.textContent = ""

    def refresh(event=None):
        request("/api/report" + query, display)

    by_id("simulate-status-btn").bind("click", refresh)
    refresh()


def qr_page():
    url = window.location.origin + "/"
    picture = document.createElement("img")
    picture.src = "/qr.png?url=" + window.encodeURIComponent(url)
    picture.alt = "소나무 지킴이 신고 바로가기 QR"
    picture.width = picture.height = 196
    document.querySelector('svg[role="img"]').replaceWith(picture)
    document.querySelector(".font-mono").textContent = url


if window.location.pathname == "/qr":
    qr_page()
elif by_id("submit-report-btn") is not None:
    ReportPage()
elif by_id("simulate-status-btn") is not None:
    status_page()
