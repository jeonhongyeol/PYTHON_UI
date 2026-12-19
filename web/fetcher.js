"use strict";
const fetcherKinds = {rpa:"RPA · 화면 자동 조작", selenium:"셀리늄 · das_common", api:"API 요청", html:"HTML 표", json:"JSON", xml:"XML", csv:"CSV 파일", xlsx:"Excel 파일", file:"파일 받기"};
let fetcherPlan = null;
let fetcherStep = 1;
let fetcherCode = "";
let fetcherFile = null;
let fetcherAlternative = "";

function fetcherShow(step){
  $("fetcherRpaFile").hidden = step !== 5 || !fetcherCode.includes("from rpa_common import");
  $("fetcherRpaFile").href = webPrefix + "/rpa_common.py";
  fetcherStep = step;
  for(const section of $("fetcherMain").querySelectorAll("section")) section.hidden = Number(section.dataset.step) !== step;
  for(const button of $("fetcherSteps").querySelectorAll("button")) button.setAttribute("aria-current", Number(button.dataset.step) === step ? "true" : "false");
  $("fetcherPrev").disabled = step === 1;
  $("fetcherNext").textContent = step === 5 ? "코드 다시 만들기" : "다음";
}

function fetcherStatus(text){
  $("fetcherStatus").textContent = text || "";
}

function fetcherPaint(){
  const plan = fetcherPlan;
  if(!plan){
    $("fetcherSideKind").textContent = "대기";
    $("fetcherSideCalls").textContent = "1건";
    $("fetcherSideSecrets").textContent = "없음";
    $("fetcherNotes").replaceChildren();
    return;
  }
  $("fetcherSideKind").textContent = fetcherKinds[plan.kind] || plan.kind;
  $("fetcherSideCalls").textContent = typeof plan.calls === "string" ? plan.calls : (plan.calls || 1) + "건";
  $("fetcherSideSecrets").textContent = (plan.secrets || []).map(item => item.header).join(", ") || "없음";
  $("fetcherNotes").replaceChildren(...(plan.notes || []).slice(0, 6).map(note => node("li", note)));
  $("fetcherResponse").disabled = plan.kind !== "api";
  $("fetcherMode").textContent = `${fetcherKinds[plan.kind] || plan.kind} · ${plan.method || "GET"} ${plan.url || "주소 없음"} · 출력 CSV`;
  if([...$("fetcherResponse").options].some(option => option.value === plan.response_kind)) $("fetcherResponse").value = plan.response_kind;
  const table = $("fetcherTable");
  const current = table.value;
  table.replaceChildren(new Option("자동", ""), ...(plan.tables || []).map(item => new Option(`${item.selector} · ${item.count ?? item.rows}행`, item.selector)));
  if([...table.options].some(option => option.value === (plan.selector || current))) table.value = plan.selector || current;
  $("fetcherColumns").replaceChildren(...(plan.columns || []).map(name => {
    const label = node("label", "");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = true;
    box.value = name;
    label.append(box, document.createTextNode(name));
    return label;
  }));
  const preview = $("fetcherPreview");
  preview.replaceChildren();
  if((plan.columns || []).length){
    const grid = document.createElement("table");
    const head = document.createElement("tr");
    for(const name of plan.columns) head.append(node("th", name));
    grid.append(head);
    for(const row of plan.rows || []){
      const line = document.createElement("tr");
      for(const cell of row) line.append(node("td", String(cell ?? "")));
      grid.append(line);
    }
    preview.append(grid);
  }
  $("fetcherLoopList").replaceChildren();
  const seen = new Set();
  for(const loop of plan.loops || []){
    seen.add(loop.name);
    fetcherLoopRow({name:loop.name, where:loop.where || "query", values:loop.values || [], checked:true, hint:(loop.labels || []).join(", ")});
  }
  for(const select of plan.selects || []){
    if(seen.has(select.name)) continue;
    fetcherLoopRow({name:select.name, where:"query", values:select.options.map(item => item.value), checked:false, hint:select.options.map(item => `${item.value} ${item.label}`).join(" · ")});
  }
}

function fetcherLoopRow(item){
  const row = node("div", "", "fetcherLoop");
  row.dataset.loop = "1";
  row.dataset.name = item.name;
  row.dataset.where = item.where || "query";
  const label = node("label", "");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = !!item.checked;
  label.append(box, document.createTextNode(`${item.name} · ${item.where === "body" ? "본문" : "쿼리"}`));
  const values = document.createElement("textarea");
  values.rows = 3;
  values.value = (item.values || []).join("\n");
  values.spellcheck = false;
  values.setAttribute("aria-label", item.name + " 반복 값");
  row.append(label, values);
  if(item.hint) row.append(node("p", item.hint));
  $("fetcherLoopList").append(row);
}

function fetcherLoops(){
  const loops = [];
  for(const row of $("fetcherLoopList").querySelectorAll("[data-loop]")){
    if(!row.querySelector("input[type=checkbox]").checked) continue;
    const values = row.querySelector("textarea").value.split(/[\n,]/).map(item => item.trim()).filter(Boolean);
    loops.push({name:row.dataset.name, where:row.dataset.where || "query", values});
  }
  return loops;
}

function fetcherColumns(){
  return [...$("fetcherColumns").querySelectorAll("input:checked")].map(input => input.value);
}

async function fetcherAnalyze(){
  fetcherAlternative = "";
  fetcherFromScreen = false;
  fetcherStatus("로컬에서 분석 중…");
  const body = {request:$("fetcherRequest").value, sample:$("fetcherSample").value, selector:$("fetcherTable")?.value || ""};
  if(fetcherFile){
    body.file_b64 = fetcherFile.b64;
    body.file_name = fetcherFile.name;
  }
  const plan = await api("nocode-fetcher", body);
  fetcherPlan = plan;
  if((plan.secrets || []).length && plan.request_view) $("fetcherRequest").value = plan.request_view;
  fetcherPaint();
  fetcherStatus((plan.notes || [])[0] || "분석을 마쳤습니다.");
}

async function fetcherGenerate(){
  if(!fetcherPlan) throw new Error("먼저 요청을 분석하세요.");
  fetcherStatus("코드를 만드는 중…");
  const made = await api("nocode-fetcher", {
    phase:"generate",
    kind:fetcherPlan.kind,
    job:$("fetcherJob").value.trim(),
    method:fetcherPlan.method,
    url:fetcherPlan.url,
    params:fetcherPlan.params,
    loops:fetcherLoops(),
    headers:fetcherPlan.headers,
    secrets:fetcherPlan.secrets,
    selector:$("fetcherTable").value || fetcherPlan.selector,
    columns:fetcherColumns(),
    record_path:fetcherPlan.record_path,
    body_kind:fetcherPlan.body_kind,
    response_kind:fetcherPlan.kind === "api" ? $("fetcherResponse").value : fetcherPlan.response_kind
  });
  fetcherCode = made.code;
  $("fetcherCode").textContent = made.code;
  $("fetcherLint").textContent = `정적 검사 ${made.lint} · 호출 ${made.calls}건 · 인증값 ${made.secrets}개 환경변수 · ${made.csv_name}`;
  fetcherPlan.calls = made.calls;
  $("fetcherSideCalls").textContent = made.calls + "건";
  fetcherStatus(made.csv_name + "로 저장하는 코드를 만들었습니다.");
}

$("fetcherOpen").onclick = () => {
  $("fetcherDialog").showModal();
  fetcherShow(fetcherStep);
  if(fetcherStep === 1) $("fetcherUrl").focus();
};
$("fetcherClose").onclick = () => $("fetcherDialog").close();
$("fetcherSteps").onclick = event => {
  const step = Number(event.target?.dataset?.step);
  if(step) fetcherShow(step);
};
$("fetcherPrev").onclick = () => fetcherShow(Math.max(1, fetcherStep - 1));
$("fetcherAnalyze").onclick = () => fetcherAnalyze().then(() => fetcherShow(2)).catch(error => fetcherStatus(error.message));
$("fetcherTable").onchange = () => {
  if(!$("fetcherRequest").value.trim() && !$("fetcherSample").value.trim() && !fetcherFile) return;
  fetcherAnalyze().catch(error => fetcherStatus(error.message));
};
$("fetcherAddLoop").onclick = () => {
  const name = $("fetcherLoopName").value.trim();
  if(!name){
    fetcherStatus("반복할 파라미터 이름을 입력하세요.");
    return;
  }
  fetcherLoopRow({name, where:"query", values:[], checked:true, hint:"값을 한 줄에 하나 또는 쉼표로 입력하세요."});
  $("fetcherLoopName").value = "";
};
$("fetcherFile").onchange = async () => {
  const file = $("fetcherFile").files[0];
  fetcherFile = null;
  if(!file) return;
  if($("fetcherFallback").open){
    $("fetcherRequest").value = "";
    $("fetcherSample").value = "";
    $("fetcherTable").value = "";
    fetcherResetResult();
  }
  if(file.size > 2_000_000){
    fetcherStatus("파일은 2MB까지입니다.");
    $("fetcherFile").value = "";
    return;
  }
  const lower = file.name.toLowerCase();
  if(lower.endsWith(".xlsx") || lower.endsWith(".xlsm")){
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for(const byte of bytes) binary += String.fromCharCode(byte);
    fetcherFile = {name:file.name, b64:btoa(binary)};
  }else{
    $("fetcherSample").value = await file.text();
  }
  fetcherStatus(file.name + "을 읽었습니다.");
  if($("fetcherFallback").open){
    try{
      await fetcherAnalyze();
      fetcherShow(2);
    }catch(error){
      $("fetcherFailure").textContent = error.message;
      fetcherStatus(error.message);
    }
  }
};
$("fetcherNext").onclick = async () => {
  try{
    if(fetcherStep === 5 && fetcherAlternative){
      await fetcherFinance(fetcherAlternative);
      return;
    }
    if(fetcherStep === 5 && fetcherFromScreen){
      if($("fetcherDialog").dataset.mode === "valid"){
        if(!validActions.length) throw new Error("재생을 누른 뒤 클릭하면 process()가 만들어집니다.");
        const made = await api("nocode-fetcher", {
          phase:"valid",
          url:(fetcherScreen && fetcherScreen.url) || $("fetcherUrl").value.trim(),
          save_path:$("fetcherOut").value.trim(),
          actions:validActions
        });
        fetcherCode = made.code;
        $("fetcherCode").textContent = made.code;
        $("fetcherValidLive").textContent = made.code;
        $("fetcherLint").textContent = `정적 검사 ${made.lint} · 클릭 ${made.calls}건`;
        fetcherStatus("재생 중. process()에 " + made.calls + "개 요소를 넣었습니다.");
        return;
      }
      await fetcherExtract();
      return;
    }
    if(fetcherStep === 1){
      await fetcherAnalyze();
      fetcherShow(2);
      return;
    }
    if(fetcherStep === 4 || fetcherStep === 5){
      await fetcherGenerate();
      fetcherShow(5);
      return;
    }
    fetcherShow(fetcherStep + 1);
  }catch(error){
    fetcherStatus(error.message);
  }
};
$("fetcherCopy").onclick = async () => {
  if(!fetcherCode) return;
  await navigator.clipboard.writeText(fetcherCode);
  fetcherStatus("코드를 복사했습니다.");
};
$("fetcherDownload").onclick = () => {
  if(fetcherCode) downloadFile("fetcher.py", fetcherCode, "text/plain;charset=utf-8");
};
$("fetcherUse").onclick = () => {
  if(fetcherCode) placeInEditor(fetcherCode, true);
};

let fetcherScreen = null;
let fetcherFromScreen = false;

function fetcherFlip(button, onText, offText){
  const next = button.getAttribute("aria-pressed") !== "true";
  button.setAttribute("aria-pressed", next ? "true" : "false");
  button.textContent = next ? onText : offText;
}

function fetcherRenderScreen(){
  $("fetcherOutputCsv").disabled = false;
  $("fetcherProductJoin").disabled = $("fetcherOutputCsv").getAttribute("aria-pressed") !== "true";
  const view = fetcherScreen;
  const root = $("fetcherScreen");
  const units = $("fetcherUnits");
  root.replaceChildren();
  units.replaceChildren();
  if(!view) return;
  if(view.job && view.job !== "sample") $("fetcherJob").value = view.job;
  const period = view.period || {};
  if((period.units || []).length){
    units.append(document.createTextNode("주기 FREQ"));
    for(const item of period.units){
      if(item.freq === "W") continue;
      const label = node("label", "");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = item.freq || item.value;
      box.checked = ["A", "M", "D"].includes(box.value);
      label.append(box, document.createTextNode(" " + (item.freq ? item.freq + " " : "") + (item.label || item.value)));
      units.append(label);
    }
  }
  if(view.title) root.append(node("h4", view.title));
  if(view.trail?.length) root.append(node("p", "탐색 경로 · " + view.trail.join(" → ")));
  if(view.candidates?.length){
    const label = node("label", "조회 API ");
    const choices = document.createElement("select");
    const conditions = node("p", "");
    view.candidates.forEach((item, index) => choices.append(new Option(item.method + " " + item.url, index)));
    const showRequest = () => {
      view.api = view.candidates[Number(choices.value)];
      conditions.textContent = "요청 조건 · " + JSON.stringify(view.api.json || view.api.params).slice(0, 400);
    };
    choices.onchange = showRequest;
    showRequest();
    label.append(choices);
    root.append(label, conditions);
  }else if(view.api){
    root.append(node("p", "API 후보 · " + (view.api.method || "GET") + " " + view.api.url));
  }
  if(view.capture) root.append(node("p", "조회 당시 조건 한 건으로 생성됩니다. 조건을 바꾸면 조회 API 분석을 다시 누르세요."));
  const hasWorkbook = view.downloads?.some(file => file.workbook);
  if(view.downloads?.length || view.request?.fields?.length || view.tables?.length || view.menus?.length || view.clicks?.length){
    const label = node("label", "입수 방식 ");
    const select = document.createElement("select");
    select.id = "fetcherSourceMode";
    select.append(new Option("자동 · API → 파일 → 표", "auto"));
    if(view.downloads?.length) select.append(new Option("파일 다운로드 사용", "file"));
    if(hasWorkbook) select.append(new Option("선택한 XLSX 원본 1개 저장 (모든 시트, CSV 변환 안 함)", "workbook"));
    if(view.tables?.length) select.append(new Option("화면 표 사용", "html"));
    if(view.tables?.length) select.append(new Option("셀리늄 · das_common 표 전체 입수 (GET · CSV)", "selenium"));
    select.append(new Option("RPA · 백그라운드 화면 조작", "rpa"));
    select.addEventListener("change", () => {
      if($("fetcherDialog").dataset.mode !== "valid"){
        $("fetcherRpaMode").setAttribute("aria-pressed", String(select.value === "rpa"));
        $("fetcherAcquire").setAttribute("aria-pressed", String(select.value !== "rpa"));
      }
      $("fetcherRpaOptions").hidden = select.value !== "rpa";
      const useBrowser = ["rpa", "selenium"].includes(select.value);
      if(useBrowser){
        for(const id of ["fetcherOutputCsv", "fetcherProductJoin"]){
          const expected = id === "fetcherProductJoin" ? "false" : "true";
          if($(id).getAttribute("aria-pressed") !== expected) $(id).click();
        }
        fetcherStatus(select.value === "rpa" ? "RPA · 화면에서 조회와 다음 버튼을 누릅니다. 생성 후 rpa_common.py도 받으세요." : "셀리늄 · 항목마다 조회해 CSV로 저장합니다. 실행 환경에 das_common.py가 필요합니다.");
      }
      $("fetcherProductJoin").disabled = useBrowser || $("fetcherOutputCsv").getAttribute("aria-pressed") !== "true";
      $("fetcherOutputCsv").disabled = useBrowser;
    });
    label.append(select);
    root.append(label);
    if($("fetcherRpaMode").getAttribute("aria-pressed") === "true"){
      select.value = "rpa";
      select.dispatchEvent(new Event("change"));
    }else if(view.via === "selenium" && view.tables?.length){
      select.value = "selenium";
      select.dispatchEvent(new Event("change"));
    }
  }
  const book = view.codelist || {};
  const bits = Object.keys(book).map(name => {
    const rows = Array.isArray(book[name]) ? book[name] : [];
    const pairs = rows.slice(0, 8).map(item => item.code + ": " + item.label);
    return pairs.length ? name + " " + pairs.join(", ") : "";
  }).filter(Boolean);
  if(bits.length) root.append(node("p", bits.join(" · ")));
  const menus = view.menus?.length ? view.menus : view.more_menus || [];
  if(menus.length){
    const box = node("div", "", "fetcherMenus");
    for(const menu of menus){
      const button = node("button", menu.label);
      button.type = "button";
      fetcherArm(button, menu);
      button.onclick = () => {
        if($("fetcherDialog").dataset.mode === "valid" && validRecording) return;
        const route = fetcherRouteSteps(menu.label, menu.action);
        fetcherLoad({phase:"query", url:menu.action, method:menu.method, fields:menu.fields, route}).catch(error => fetcherStatus(error.message));
      };
      box.append(button);
    }
    if(view.request || menus.length > 10){
      const details = document.createElement("details");
      details.open = !view.request && !view.tables?.length;
      details.append(node("summary", "관련 메뉴 (" + menus.length + ")"));
      const search = document.createElement("input");
      search.type = "search";
      search.placeholder = "메뉴 검색";
      search.setAttribute("aria-label", "메뉴 검색");
      search.oninput = () => {
        const term = search.value.trim().toLowerCase();
        for(const button of box.children) button.hidden = !button.textContent.toLowerCase().includes(term);
      };
      details.append(search, box);
      root.append(details);
    }else root.append(box);
  }
  if((view.downloads || []).length > 1){
    const label = node("label", "받을 파일 ");
    const choices = document.createElement("select");
    choices.id = "fetcherDownloadChoice";
    view.downloads.forEach((file, index) => {
      choices.append(new Option(file.label + " · " + new URL(file.url).pathname.split("/").pop(), index));
    });
    if(hasWorkbook){
      const source = $("fetcherSourceMode");
      source.onchange = () => {
        const original = source.value === "workbook";
        for(const option of choices.options){
          option.disabled = original && !view.downloads[Number(option.value)].workbook;
        }
        if(choices.selectedOptions[0]?.disabled){
          choices.selectedIndex = view.downloads.findIndex(file => file.workbook);
        }
      };
    }
    label.append(choices);
    root.append(label);
  }
  const request = view.request;
  if(request){
    const form = node("div", "");
    form.id = "fetcherFields";
    for(const field of request.fields || []){
      if(field.kind === "hidden"){
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.dataset.name = field.name;
        hidden.dataset.kind = "hidden";
        hidden.value = field.value || "";
        form.append(hidden);
        continue;
      }
      const wrap = node("div", "");
      wrap.append(node("strong", field.label || field.name));
      if(field.kind === "select"){
        const select = document.createElement("select");
        select.dataset.name = field.name;
        select.dataset.kind = "select";
        select.multiple = Boolean(field.multiple);
        for(const option of field.options || []){
          const item = new Option(option.label || option.value, option.value);
          item.selected = select.multiple ? (field.value || []).includes(option.value) : option.value === field.value;
          select.append(item);
        }
        fetcherArm(select, field);
        wrap.append(select);
      }else if(field.kind === "radio" || field.kind === "check"){
        const line = node("div", "", "fetcherChecks");
        for(const option of field.options || []){
          const label = node("label", "");
          const box = document.createElement("input");
          box.type = field.kind === "radio" ? "radio" : "checkbox";
          box.name = "screen-" + field.name;
          box.value = option.value;
          box.dataset.name = field.name;
          box.dataset.kind = field.kind;
          box.checked = field.kind === "check" ? (field.value || []).includes(option.value) : field.value === option.value;
          fetcherArm(box, option.locator ? option : field);
          label.append(box, document.createTextNode(option.label || option.value));
          line.append(label);
        }
        wrap.append(line);
      }else{
        const input = document.createElement("input");
        input.dataset.name = field.name;
        input.dataset.kind = "text";
        if(field.date_bounds){
          input.type = "date";
          [input.min, input.max] = field.date_bounds;
        }
        input.value = field.value || "";
        wrap.append(input);
      }
      form.append(wrap);
    }
    form.addEventListener("change", ({target}) => {
      const name = target.dataset.name;
      const product = view.products;
      if(name && (name === product?.field || (product?.flags && product.options.some(option => option.code === name)))){
        const all = $("fetcherAllItems");
        all.setAttribute("aria-pressed", "false");
        all.textContent = "선택 항목만";
      }
      if(name && (target.type === "date" || Object.values(view.period?.roles || {}).includes(name))){
        const period = $("fetcherPeriodAll");
        period.setAttribute("aria-pressed", "false");
        period.textContent = "현재 기간만";
      }
    });
    root.append(form);
  }
  for(const click of view.clicks || []){
    const button = node("button", click.label || click.locator.identifier);
    button.type = "button";
    fetcherArm(button, click);
    root.append(button);
  }
  (view.tables || []).forEach((table, index) => {
    const button = node("button", `${table.category || "표"} · ${table.headers.slice(0,3).join(" / ")} · ${table.count}행`);
    button.title = table.selector;
    button.type = "button";
    button.dataset.table = "1";
    button.dataset.selector = table.selector;
    button.setAttribute("aria-pressed", index === 0 ? "true" : "false");
    button.onclick = () => {
      for(const item of root.querySelectorAll("[data-table]")) item.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-pressed", "true");
      const source = $("fetcherSourceMode");
      if(source && !["rpa", "selenium"].includes(source.value)){
        source.value = "html";
        source.onchange?.();
      }
    };
    root.append(button);
    const grid = document.createElement("table");
    const head = document.createElement("tr");
    for(const cell of table.headers || []) head.append(node("th", String(cell)));
    grid.append(head);
    for(const row of table.rows || []){
      const line = document.createElement("tr");
      for(const cell of row) line.append(node("td", String(cell ?? "")));
      grid.append(line);
    }
    root.append(grid);
  });
  if((view.notes || []).length) root.append(node("p", view.notes[0]));
}

function fetcherFieldValues(){
  const fields = {};
  const root = $("fetcherFields");
  if(!root) return fields;
  for(const input of root.querySelectorAll("[data-name]")){
    const name = input.dataset.name;
    if(input.dataset.kind === "check"){
      if(!input.checked) continue;
      fields[name] = fields[name] || [];
      fields[name].push(input.value);
    }else if(input.dataset.kind === "radio"){
      if(input.checked) fields[name] = input.value;
    }else fields[name] = input.multiple ? [...input.selectedOptions].map(option=>option.value) : input.value;
  }
  return fields;
}

function fetcherResetResult(){
  fetcherAlternative = "";
  fetcherFromScreen = false;
  fetcherCode = "";
  fetcherPlan = null;
  $("fetcherCode").textContent = "";
  $("fetcherLint").textContent = "";
  fetcherPaint();
}

let fetcherLoadSerial=0;
async function fetcherLoad(body, preserveForm=false){
  const serial=++fetcherLoadSerial;
  fetcherResetResult();
  $("fetcherFailure").textContent = "";
  $("fetcherFallback").open = false;
  const previous=fetcherScreen;
  $("fetcherExtractBtn").disabled = true;
  $("fetcherQueryBtn").disabled = true;
  $("fetcherDiscover").disabled = $("fetcherInspect").disabled = true;
  fetcherStatus(body.phase === "discover" ? "하위 메뉴에서 수치 자료를 찾는 중…" :
    body.phase === "inspect_query" ? "브라우저에서 조회 요청을 분석하는 중…" : "화면을 불러오는 중…");
  try{
    const result = await api("nocode-fetcher", body);
    if(serial !== fetcherLoadSerial) return;
    // 주기가 없는 금융 공시도 조회 후 새 상품 목록을 반환할 수 있습니다.
    const priorNames = new Set(previous?.request?.fields.map(field => field.name));
    const hasUpdatedForm = result.request?.fields.some(field =>
      field.kind !== "hidden" && priorNames.has(field.name)
    );
    if(preserveForm && previous?.request && !hasUpdatedForm){
      result.request={...previous.request, fields:previous.request.fields.map(field=>({
        ...field, value:Object.hasOwn(body.fields,field.name)?body.fields[field.name]:field.kind==="check"?[]:field.value
      }))};
      result.period=previous.period;
      result.products=previous.products;
      result.codelist=previous.codelist;
    }
    if(Array.isArray(body.route)) result.route = body.route;
    fetcherScreen = result;
    fetcherRenderScreen();
    fetcherStatus((result.notes || [])[0] || "화면을 불러왔습니다.");
  }catch(error){
    if(serial === fetcherLoadSerial){
      $("fetcherFailure").textContent = error.message;
      $("fetcherFallback").open = true;
      $("fetcherFallback").scrollIntoView({block:"nearest"});
      throw error;
    }
  }finally{
    if(serial === fetcherLoadSerial){
      $("fetcherDiscover").disabled = $("fetcherInspect").disabled = false;
      $("fetcherExtractBtn").disabled = !fetcherScreen;
      $("fetcherQueryBtn").disabled = !fetcherScreen?.request;
    }
  }
}

async function fetcherFinance(product){
  const serial = ++fetcherLoadSerial;
  fetcherResetResult();
  const made = await api("nocode-fetcher", {
    phase:"finlife", product, save_path:$("fetcherOut").value.trim()
  });
  if(serial !== fetcherLoadSerial) return;
  fetcherAlternative = product;
  fetcherFromScreen = false;
  fetcherCode = made.code;
  $("fetcherCode").textContent = made.code;
  $("fetcherLint").textContent = "정적 검사 통과 · 금감원 비교공시 · " + made.csv_name;
  fetcherPlan = {kind:"api", method:"GET", url:made.url, calls:"페이지별", notes:made.notes,
    secrets:[{header:"FINLIFE_API_KEY"}], columns:[], rows:[], loops:[], tables:[]};
  fetcherPaint();
  fetcherShow(5);
  fetcherStatus("금감원 대체 공시 코드 생성 완료 · 실행에는 FINLIFE_API_KEY가 필요합니다.");
}
$("fetcherDeposit").onclick = () => fetcherFinance("deposit").catch(error => fetcherStatus(error.message));
$("fetcherCredit").onclick = () => fetcherFinance("credit").catch(error => fetcherStatus(error.message));
$("fetcherLocalSource").onclick = () => {
  $("fetcherFile").value = "";
  $("fetcherFile").click();
};

async function fetcherExtract(){
  fetcherAlternative = "";
  if(!fetcherScreen) throw new Error("먼저 이동으로 화면을 여세요.");
  if($("fetcherRpaMode").getAttribute("aria-pressed") === "true" && $("fetcherSourceMode") && $("fetcherSourceMode").value !== "rpa"){
    throw new Error("조회 조건이나 표가 있는 화면으로 이동하세요.");
  }
  const units = [...$("fetcherUnits").querySelectorAll("input:checked")].map(input => input.value);
  const field = fetcherScreen.products?.field;
  const values = fetcherFieldValues();
  const pickedValue = field ? values[field] : null;
  let products = Array.isArray(pickedValue) ? pickedValue : pickedValue ? [pickedValue] : [];
  if(fetcherScreen.products?.flags){
    const codes = new Set((fetcherScreen.products.options || []).map(option => option.code));
    products = [...$("fetcherScreen").querySelectorAll("input[data-kind=check]:checked")]
      .map(input => input.dataset.name)
      .filter(name => codes.has(name));
  }
  if ($("fetcherAllItems").getAttribute("aria-pressed") === "true") products = null;
  const picked = $("fetcherScreen").querySelector("[data-table][aria-pressed=true]");
  const download = fetcherScreen.downloads?.[Number($("fetcherDownloadChoice")?.value || 0)];
  const route = [...(fetcherScreen.route || [])];
  if(download && !["rpa", "selenium"].includes($("fetcherSourceMode")?.value) && !route.some(step => step.kind === "file" || step.kind === "popup")){
    route.push({kind: download.popup_label ? "popup" : "file", label: download.popup_label || download.label || "파일", url: download.url || ""});
  }
  fetcherStatus("클릭한 조건으로 코드를 만드는 중…");
  const made = await api("nocode-fetcher", {
    phase:"screen",
    screen:{...fetcherScreen, route},
    job:$("fetcherJob").value.trim(),
    save_path:$("fetcherOut").value.trim(),
    units,
    products,
    fields:values,
    download:Number($("fetcherDownloadChoice")?.value || 0),
    source_mode:$("fetcherRpaMode").getAttribute("aria-pressed") === "true" ? "rpa" : ($("fetcherSourceMode")?.value || "auto"),
    rpa_output:$("fetcherRpaOutput").value,
    rpa_record:$("fetcherRpaRecord").checked,
    rpa_desktop:$("fetcherRpaDesktop").checked,
    rpa_button:$("fetcherRpaButton").value.trim(),
    product_mode:$("fetcherProductJoin").getAttribute("aria-pressed") === "true" ? "join" : "each",
    period_mode:$("fetcherPeriodAll").getAttribute("aria-pressed") === "true" ? "all" : "current",
    save_mode:$("fetcherSaveYear").getAttribute("aria-pressed") === "true" ? "year" : $("fetcherSaveItem").getAttribute("aria-pressed") === "true" ? "item" : "one",
    output:$("fetcherOutputCsv").getAttribute("aria-pressed") === "true" ? "csv" : "json",
    selector:picked ? picked.dataset.selector : ""
  });
  fetcherFromScreen = true;
  fetcherCode = made.code;
  $("fetcherCode").textContent = made.code;
  $("fetcherLint").textContent = `정적 검사 ${made.lint} · 기본 요청 ${made.calls}건 · ${made.csv_name}`;
  fetcherPlan = {kind:made.kind, calls:made.calls, notes:made.notes || [], secrets:[], columns:[], rows:[], loops:[], tables:fetcherScreen.tables || []};
  fetcherPaint();
  fetcherShow(5);
  fetcherStatus(made.csv_name + "로 저장하는 process()를 만들었습니다.");
}

$("fetcherDiscover").onclick = () => {
  fetcherLoad({phase:"discover", url:$("fetcherUrl").value.trim(), topic:$("fetcherTopic").value.trim()})
    .catch(error => fetcherStatus(error.message));
};
$("fetcherInspect").onclick = () => {
  fetcherLoad({phase:"inspect_query", url:fetcherScreen?.url || $("fetcherUrl").value.trim(),
    topic:$("fetcherTopic").value.trim(), prior:fetcherScreen?.route || [], fields:fetcherFieldValues()})
    .catch(error => fetcherStatus(error.message));
};
function fetcherRouteSteps(label, url){
  const prior = fetcherScreen?.route || [];
  return [...prior, {kind: prior.length ? "menu" : "open", label: label || "화면", url}];
}

$("fetcherGoBtn").onclick = () => {
  fetcherScreen = null;
  fetcherRenderScreen();
  const url = $("fetcherUrl").value.trim();
  fetcherLoad({phase:"open", url, route:[{kind:"open", label:"시작 화면", url}]}).catch(error => fetcherStatus(error.message));
};
$("fetcherUrl").addEventListener("keydown", event => {
  if(event.key === "Enter"){
    event.preventDefault();
    $("fetcherGoBtn").click();
  }
});
$("fetcherQueryBtn").onclick = () => {
  const request = fetcherScreen && fetcherScreen.request;
  if(!request){
    fetcherStatus("조회할 화면을 먼저 여세요.");
    return;
  }
  const fields = fetcherFieldValues();
  const button = (request.fields || []).find(field => field.kind === "hidden" && /download|csv|excel|조회|받기/i.test(`${field.name} ${field.value || ""}`));
  const label = (button && button.value) || (/search/i.test(request.action || "") ? "검색" : "조회");
  const route = [...(fetcherScreen.route || []), {kind:"query", label, url:request.action}];
  fetcherLoad({phase:"query", url:request.action, method:request.method, fields, route},true).catch(error => fetcherStatus(error.message));
};
$("fetcherExtractBtn").onclick = () => fetcherExtract().catch(error => fetcherStatus(error.message));
$("fetcherPeriodAll").onclick = () => fetcherFlip($("fetcherPeriodAll"), "전체 기간", "현재 기간만");
$("fetcherAllItems").onclick = () => fetcherFlip($("fetcherAllItems"), "전체 항목", "선택 항목만");
$("fetcherProductJoin").onclick = () => fetcherFlip($("fetcherProductJoin"), "옵션 한 번에", "옵션마다");
$("fetcherOutputCsv").onclick = () => {
  const button = $("fetcherOutputCsv");
  fetcherFlip(button, "CSV 저장", "원본 JSON · 요청별 저장");
  const raw = button.getAttribute("aria-pressed") === "false";
  for(const id of ["fetcherSaveOne", "fetcherSaveYear", "fetcherSaveItem", "fetcherProductJoin"]){
    $(id).disabled = raw;
  }
  fetcherStatus(raw ? "JSON 응답을 연월_항목_옵션별로 저장합니다. HTML 표는 CSV로 합칩니다." : "CSV 저장 방식을 선택하세요.");
};

function fetcherSaveMode(mode){
  $("fetcherSaveOne").setAttribute("aria-pressed", mode === "one" ? "true" : "false");
  $("fetcherSaveYear").setAttribute("aria-pressed", mode === "year" ? "true" : "false");
  $("fetcherSaveItem").setAttribute("aria-pressed", mode === "item" ? "true" : "false");
}
$("fetcherSaveOne").onclick = () => fetcherSaveMode("one");
$("fetcherSaveYear").onclick = () => fetcherSaveMode("year");
$("fetcherSaveItem").onclick = () => fetcherSaveMode("item");

let validRecording = false;
let validActions = [];

function fetcherArm(element, meta){
  const locator = meta && meta.locator;
  if(!locator) return;
  element.dataset.by = locator.by;
  element.dataset.identifier = locator.identifier;
  element.dataset.frames = JSON.stringify(meta.frames || []);
  element.dataset.popup = meta.popup ? JSON.stringify(meta.popup) : "";
  element.dataset.record = meta.kind === "select" ? "select" : "click";
  element.addEventListener(element.dataset.record === "select" ? "change" : "click", () => {
    if($("fetcherDialog").dataset.mode !== "valid" || !validRecording) return;
    validRecord({
      call: element.dataset.record === "select" ? "select_dropdown_by_value" : "click_element",
      by: element.dataset.by,
      identifier: element.dataset.identifier,
      value: element.value || "",
      frames: JSON.parse(element.dataset.frames || "[]"),
      popup: element.dataset.popup ? JSON.parse(element.dataset.popup) : null
    });
  });
}

async function validRecord(action){
  validActions.push(action);
  try{
    const made = await api("nocode-fetcher", {
      phase:"valid",
      url:(fetcherScreen && fetcherScreen.url) || $("fetcherUrl").value.trim(),
      save_path:$("fetcherOut").value.trim(),
      actions:validActions
    });
    fetcherFromScreen = true;
    fetcherCode = made.code;
    $("fetcherCode").textContent = made.code;
    $("fetcherValidLive").textContent = made.code;
    $("fetcherLint").textContent = `정적 검사 ${made.lint} · 클릭 ${made.calls}건`;
    fetcherStatus("재생 중. process()에 " + made.calls + "개 요소를 넣었습니다.");
  }catch(error){
    validActions.pop();
    fetcherStatus(error.message);
  }
}

$("fetcherRpaOutput").onchange = () => {
  const file = $("fetcherRpaOutput").value === "file";
  $("fetcherRpaButton").hidden = !file;
  fetcherStatus(file ? "원본 파일은 조회 조합마다 별도로 저장됩니다." : "결과 표를 CSV로 저장합니다.");
};

function fetcherMode(mode){
  $("fetcherRpaOptions").hidden = mode !== "rpa";
  $("fetcherDialog").dataset.mode = mode === "rpa" ? "acquire" : mode;
  $("fetcherRpaMode").setAttribute("aria-pressed", String(mode === "rpa"));
  const source = $("fetcherSourceMode");
  if(source && (mode === "rpa" || source.value === "rpa")){
    const next = mode === "rpa" ? "rpa" : "auto";
    if([...source.options].some(o => o.value === next)){
      source.value = next;
      source.dispatchEvent(new Event("change"));
    }
  }
  $("fetcherAcquire").setAttribute("aria-pressed", mode === "acquire" ? "true" : "false");
  $("fetcherValidMode").setAttribute("aria-pressed", mode === "valid" ? "true" : "false");
  if(mode === "rpa"){
    fetcherStatus("RPA · 공개 조회 화면으로 이동해 표를 고르고 Python 코드 만들기를 누르세요.");
    return;
  }
  fetcherStatus(mode === "valid" ? "정지 상태입니다. 이동한 뒤 재생을 누르면 클릭이 process()에 들어갑니다." : "입수 화면입니다. 조건을 고르고 추출하면 process()가 만들어집니다.");
}

$("fetcherRpaMode").onclick = () => fetcherMode("rpa");
$("fetcherAcquire").onclick = () => fetcherMode("acquire");
$("fetcherValidMode").onclick = () => fetcherMode("valid");
$("fetcherRecord").onclick = () => {
  validRecording = true;
  $("fetcherRecord").setAttribute("aria-pressed", "true");
  $("fetcherPause").setAttribute("aria-pressed", "false");
  fetcherStatus("재생 중. 클릭과 옵션 변경만 코드로 적습니다.");
};
$("fetcherPause").onclick = () => {
  validRecording = false;
  $("fetcherRecord").setAttribute("aria-pressed", "false");
  $("fetcherPause").setAttribute("aria-pressed", "true");
  fetcherStatus("정지. 이제 누르는 이동은 코드에 넣지 않습니다.");
};
