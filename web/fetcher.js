"use strict";
(()=>{
// Keep one live form in memory. Moving it preserves file inputs, listeners and drafts.
const launch = document.getElementById("fetcherOpen");
const form = document.getElementById("fetcherDialog");
const marker = document.createComment("PyNote fetcher");
form.before(marker);
let popup = null;
const $ = id => form.ownerDocument.getElementById(id) || document.getElementById(id);

function restoreForm(child){
  if(child !== popup) return;
  form.close();
  setExpanded(false);
  marker.after(form);
  popup = null;
}
function closeFetcher(){
  const child = popup;
  if(!child){ form.close(); return; }
  restoreForm(child);
  child.close();
}
function openFetcher(){
  if(popup && !popup.closed){ popup.focus(); return; }
  if(popup) restoreForm(popup);
  const width = Math.min(1280, screen.availWidth - 32);
  const height = Math.min(900, screen.availHeight - 96);
  const child = window.open("", "_blank", "popup=yes,resizable=yes,scrollbars=yes,width="+width+",height="+height);
  if(child){
    popup = child;
    const doc = child.document;
    doc.documentElement.lang = "ko";
    doc.title = "PyNote · 입수 코드 작성";
    const css = doc.createElement("link");
    css.rel = "stylesheet";
    css.href = document.querySelector('link[rel="stylesheet"]').href;
    doc.head.append(css);
    doc.body.className = "fetcherWindow";
    doc.body.append(form);
    child.addEventListener("pagehide",()=>restoreForm(child),{once:true});
    form.show();
    child.focus();
  }else{
    setExpanded(false);
    form.showModal();
    fetcherStatus("새 창이 차단되었습니다. 오른쪽 아래 모서리를 끌어 크기를 조절하세요.");
  }
  fetcherShow(fetcherStep);
  if(fetcherStep === 1) $("fetcherUrl").focus();
}
let savedBounds=null;
function setExpanded(active){
  if(!active) savedBounds=null;
  form.classList.toggle("expanded",active);
  const button=$("fetcherExpand");
  button.textContent=active?"원래 크기":"전체 화면";
  button.setAttribute("aria-pressed",String(active));
}
$("fetcherExpand").onclick=()=>{
  if(!popup){ setExpanded(!form.classList.contains("expanded")); return; }
  const child=popup;
  const screen=child.screen;
  if(savedBounds){
    child.resizeTo(savedBounds.width,savedBounds.height);
    child.moveTo(savedBounds.x,savedBounds.y);
    setExpanded(false);
    return;
  }
  savedBounds={width:child.outerWidth,height:child.outerHeight,x:child.screenX,y:child.screenY};
  child.moveTo(screen.availLeft||0,screen.availTop||0);
  child.resizeTo(screen.availWidth,screen.availHeight);
  setExpanded(true);
  child.setTimeout(()=>{
    if(child===popup && savedBounds && (child.outerWidth<screen.availWidth-32 || child.outerHeight<screen.availHeight-32)){
      setExpanded(false);
      fetcherStatus("창 크기 변경이 제한됩니다. 브라우저의 F11 키를 사용하세요.");
    }
  },500);
};
const grip=$("fetcherGrip");
grip.onpointerdown=event=>{
  if(!popup || event.button!==0 || form.ownerDocument.fullscreenElement) return;
  const child=popup;
  const {screenX,screenY,pointerId}=event;
  const {outerWidth,outerHeight}=child;
  grip.setPointerCapture(pointerId);
  grip.onpointermove=move=>{
    if(move.pointerId!==pointerId || child!==popup) return;
    child.resizeTo(Math.max(420,outerWidth+move.screenX-screenX),
                   Math.max(360,outerHeight+move.screenY-screenY));
  };
};
grip.onlostpointercapture=()=>{ grip.onpointermove=null; };
launch.onclick = openFetcher;
$("fetcherClose").onclick = closeFetcher;
window.addEventListener("pagehide",()=>{ if(popup) closeFetcher(); });

const fetcherKinds = {selenium:"셀리늄 · das_common", api:"API 요청", html:"HTML 표", json:"JSON", xml:"XML", csv:"CSV 파일", xlsx:"Excel 파일", file:"파일 받기"};
let fetcherPlan = null;
let fetcherStep = 1;
let fetcherCode = "";
let fetcherValidCode = "";
let fetcherCodeName = "입수.py";
let fetcherFile = null;
let fetcherAlternative = "";

let preferredFormat = "csv";
function updateSettings(){
  const view = fetcherScreen;
  const ready = Boolean(view);
  const quick = $("fetcherQuickData");
  const apiReady = !quick.hidden && $("fetcherQuickMake");
  const source = $("fetcherSourceMode")?.value || "auto";
  const canExcel = ready && source==="auto" && !$("fetcherQuickExcel").hidden;
  const canJson = ready && source==="auto" && (apiReady ? quick.dataset.json==="true" :
    (view.api && /json/i.test(view.api.media || "application/json")));
  if((preferredFormat==="xlsx" && !canExcel) || (preferredFormat==="json" && !canJson)) preferredFormat="csv";
  for(const btn of $("fetcherFormats").querySelectorAll("button")){
    const fmt=btn.dataset.format;
    btn.disabled = !ready || (fmt==="xlsx" && !canExcel) || (fmt==="json" && !canJson);
    btn.setAttribute("aria-pressed", String(preferredFormat===fmt));
  }
  if(apiReady) $("fetcherQuickMake").hidden=source!=="auto" || preferredFormat==="xlsx";
  const csv = $("fetcherOutputCsv");
  if(!csv.disabled && (csv.getAttribute("aria-pressed")==="false") !== (preferredFormat==="json")) csv.click();
  $("fetcherSplit").disabled = preferredFormat!=="csv";
  $("fetcherSplit").closest("label").hidden=preferredFormat!=="csv";
  $("fetcherSplit").querySelector('[value="item"]').disabled = !view?.products?.options?.length || Boolean(apiReady);
  if($("fetcherSplit").selectedOptions[0]?.disabled) fetcherSaveMode("one");
  const active = fetcherStep===1 && ready;
  $("fetcherPick").disabled=!ready;
  $("fetcherSteps").querySelector('[data-step="5"]').disabled=!fetcherCode;
  $("fetcherReview").hidden=!fetcherPlan || Boolean(fetcherPlan.customs);
  $("fetcherSteps").querySelector('[data-step="1"]').setAttribute("aria-current",String(!ready && fetcherStep===1));
  $("fetcherPick").setAttribute("aria-current",String(active));
  $("fetcherExplore").hidden=!ready;
  $("fetcherQueryBtn").hidden=!view?.request;
  $("fetcherInteractive").hidden=!ready && !$("fetcherFallback").open;
  $("fetcherGuide").textContent=!ready?"주소를 붙여 넣고 자료 찾기를 누르세요.":capturedGuide();
  function capturedGuide(){
    if(quick.dataset.stale==="true") return "조건이 바뀌었습니다. 변경한 조건으로 검색해 주세요.";
    if(apiReady && source==="auto") return $("fetcherFiscalField")?.value?
      "전체 연도가 선택됐습니다. 코드 생성 전에 두 연도의 요청을 비교합니다.":
      "미리보기에서 원하는 자료인지 확인한 뒤 입수.py 만들기를 누르세요.";
    if(view.tables?.length || view.downloads?.length) return "받을 표나 파일을 고르고 코드 만들기를 누르세요.";
    return "아래 관련 메뉴에서 자료를 선택하거나 브라우저에서 직접 선택하세요.";
  }
  $("fetcherHeading").textContent=ready?"받을 자료를 선택하세요":"어디에서 자료를 받을까요?";
  $("fetcherSide").hidden=(!ready || customsPanel.open) && fetcherStep===1;
  $("fetcherSettings").hidden=!active;
  $("fetcherResultSummary").hidden=fetcherStep===1;
  $("fetcherActualFormat").textContent=(fetcherPlan?.output || "csv").toUpperCase();
  $("fetcherNext").hidden=fetcherStep===1;
  $("fetcherPrev").hidden=fetcherStep===1;
  const excel=preferredFormat==="xlsx";
  const mode=$("fetcherGenerateMode").value;
  const fiscal=$("fetcherFiscalField");
  const captured=apiReady && source==="auto" && mode==="acquire" && !excel;
  const checks=$("fetcherQuickExcel").querySelectorAll("input:checked").length;
  const bulk=quick.querySelector(".seriesAll input:checked");
  const calls=bulk && captured?null:excel?checks:captured && quick.dataset.captured==="true"?
    (fiscal?.value ? Number(fiscal.dataset.count) : 1):null;
  const estimate=$("fetcherEstimate");
  estimate.replaceChildren();
  const entries=[["조회 범위",bulk && captured?"선택한 항목의 모든 조합":excel?"선택한 원본":captured && fiscal?.value?"전체 회계연도":captured?"검색 조건":"화면 선택 조건"],
    ["예상 호출",calls===null?"생성 시 계산":calls+"건"],
    ["파일 형식",excel?"엑셀 원본":preferredFormat.toUpperCase()],
    ["생성 코드",excel || mode==="acquire"?"입수.py":mode==="valid"?"검수_입수.py":"입수 + 검증"]];
  if(preferredFormat==="json" && captured) entries.splice(3,0,["저장 파일",calls===null?"요청마다 1개":calls+"개"]);
  for(const [key,value] of entries){
    const row=node("div","");
    row.append(node("span",key),node("strong",value));
    estimate.append(row);
  }
  $("fetcherExtractBtn").textContent=quick.dataset.stale==="true" && !excel && source==="auto"?"변경한 조건으로 검색":excel?"선택한 엑셀 코드 만들기":mode==="acquire"?"입수.py 만들기 →":"코드 만들기 →";
}
$("fetcherPick").onclick=()=>{
  customsPanel.open=false;
  fetcherShow(1);
  $("fetcherQuickData").scrollIntoView({block:"nearest"});
};
$("fetcherFormats").onclick=e=>{
  const fmt=e.target.dataset.format;
  if(!fmt) return;
  preferredFormat=fmt;
  updateSettings();
  if(fmt==="xlsx") $("fetcherQuickExcel").scrollIntoView({block:"center"});
};
$("fetcherSplit").onchange=()=>fetcherSaveMode($("fetcherSplit").value);
form.addEventListener("change",updateSettings);
function buildSelected(){
  if(preferredFormat==="xlsx"){
    const groups=[...$("fetcherQuickExcel").querySelectorAll("[data-quick-excel]")].filter(b=>!b.disabled);
    if(groups.length!==1){
      $("fetcherQuickExcel").scrollIntoView({block:"center"});
      fetcherStatus("원본 파일 또는 화면 버튼 중 한 그룹에서 자료를 선택하세요.");
      return;
    }
    groups[0].click();
    return;
  }
  if(($("fetcherSourceMode")?.value || "auto")==="auto" && $("fetcherGenerateMode").value==="acquire" && !$("fetcherQuickData").hidden){
    if($("fetcherQuickData").dataset.stale==="true"){
      $("fetcherReportSearch")?.click();
      return;
    }
    if($("fetcherQuickMake")){
      $("fetcherQuickMake").click();
      return;
    }
  }
  fetcherExtract().catch(error=>fetcherStatus(error.message));
}

function fetcherShow(step){
  fetcherStep = step;
  for(const section of $("fetcherMain").querySelectorAll("section[data-step]")) section.hidden = Number(section.dataset.step) !== step;
  for(const button of $("fetcherSteps").querySelectorAll("button")) button.setAttribute("aria-current", Number(button.dataset.step) === step ? "true" : "false");
  $("fetcherPrev").disabled = step === 1;
  $("fetcherNext").textContent = step === 5 ? "코드 다시 만들기" : "다음";
  updateSettings();
  $("fetcherMain").closest(".fetcherFrame").scrollTop=0;
}

function fetcherStatus(text){
  $("fetcherStatus").textContent = text || "";
}

function fetcherPaint(){
  $("fetcherAddLoop").parentElement.hidden = fetcherFromScreen;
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
  $("fetcherMode").textContent = [fetcherKinds[plan.kind] || plan.kind,
    [plan.method,plan.url].filter(Boolean).join(" "), "출력 "+(plan.output || "csv").toUpperCase()].filter(Boolean).join(" · ");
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
  if(fetcherFromScreen){
    const summary = plan.fiscal_years?.length
      ? "자동 반복 · "+plan.fiscal_field+" · "+plan.fiscal_years.length+"건 · "+plan.fiscal_years.join(", ")
      : "화면에서 생성한 코드입니다. 1단계에서 조회 조건과 반복 범위를 선택하세요.";
    $("fetcherLoopList").append(node("p",summary));
  }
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
  if($("fetcherGenerateMode").value !== "acquire") throw new Error("검증 코드는 조회 화면의 결과 표를 연 뒤 생성하세요.");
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

$("fetcherSteps").onclick = event => {
  const step = Number(event.target?.dataset?.step);
  if(step) fetcherShow(step);
  if(step===1) $("fetcherUrl").focus();
};
$("fetcherPrev").onclick = () => fetcherShow(fetcherFromScreen && fetcherStep===5 ? 1 : Math.max(1, fetcherStep - 1));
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
    if(fetcherStep === 5 && fetcherPlan?.customs && form.dataset.mode === "acquire"){
      await makeCustoms(fetcherPlan.customs);
      return;
    }
    if(fetcherStep === 5 && fetcherAlternative){
      await fetcherFinance(fetcherAlternative);
      return;
    }
    if([4,5].includes(fetcherStep) && fetcherFromScreen){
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
      await fetcherExtract(fetcherPlan?.quick);
      return;
    }
    if(fetcherStep === 1){
      if(!$("fetcherRequest").value.trim() && !$("fetcherSample").value.trim() && !fetcherFile){
        $("fetcherGoBtn").click();
        return;
      }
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
  try{ await form.ownerDocument.defaultView.navigator.clipboard.writeText(fetcherCode); }
  catch{ fetcherStatus("클립보드 권한을 확인하거나 Python 다운로드를 사용하세요."); return; }
  fetcherStatus("코드를 복사했습니다.");
};
$("fetcherDownload").onclick = () => {
  if(fetcherCode) downloadFile(fetcherCodeName, fetcherCode, "text/plain;charset=utf-8");
};
$("fetcherValidDownload").onclick = () => {
  if(fetcherValidCode) downloadFile("검수_입수.py", fetcherValidCode, "text/plain;charset=utf-8");
};
$("fetcherUse").onclick = () => {
  if(!fetcherCode) return;
  if(popup) window.focus();
  else form.close();
  placeInEditor(fetcherCode, true);
};

let fetcherScreen = null;
let fetcherFromScreen = false;

function fetcherFlip(button, onText, offText){
  const next = button.getAttribute("aria-pressed") !== "true";
  button.setAttribute("aria-pressed", next ? "true" : "false");
  button.textContent = next ? onText : offText;
}

function renderQuickExcel(view){
  const panel = $("fetcherQuickExcel");
  panel.replaceChildren();
  panel.hidden = true;
  if(!view) return;
  const files = (view.downloads || []).map((file,index)=>({...file,index})).filter(file=>file.workbook);
  const buttons = (view.excel_buttons || []).map((button,index)=>({...button,index}));
  if(!files.length && !buttons.length) return;
  panel.hidden = false;
  panel.append(node("strong","② 받을 엑셀을 선택하세요"));
  for(const [mode, items] of [["workbook",files],["excel_click",buttons]]){
    if(!items.length) continue;
    const group = node("div","");
    group.style.marginTop = "8px";
    group.append(node("div", mode === "workbook" ? "원본 파일 · 모든 시트 저장" :
      "화면 버튼 · 처음 열린 조건으로 저장 (실행 시 das_common.py 필요)"));
    const list = node("div","");
    list.style.cssText = "max-height:190px;overflow:auto;margin:6px 0";
    const checks = items.map(({index,label},i)=>{
      const row = node("label","");
      row.style.cssText = "display:flex;align-items:center;gap:8px;cursor:pointer;padding:5px";
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = index;
      check.style.cssText = "width:16px;height:16px;flex:none";
      check.checked = items.length === 1;
      row.append(check, (i+1)+". "+(label || "엑셀 파일"));
      list.append(row);
      return check;
    });
    const all = node("button","");
    const make = node("button","");
    make.type = all.type = "button";
    make.className = "solid";
    make.dataset.quickExcel = mode;
    const selected = ()=>checks.filter(check=>check.checked).map(check=>Number(check.value));
    function refresh(){
      const n = selected().length;
      all.textContent = n === checks.length ? "전체 해제" : "전체 선택";
      make.disabled = !n;
      make.textContent = n ? "③ 선택한 "+n+"개 입수.py 만들기" : "받을 항목을 선택하세요";
    }
    all.onclick = ()=>{
      const pick = selected().length !== checks.length;
      checks.forEach(check=>check.checked=pick);
      refresh();
      updateSettings();
    };
    list.onchange = refresh;
    const status = node("div","");
    status.setAttribute("role","status");
    make.onclick = async ()=>{
      if($("fetcherGoBtn").disabled || view !== fetcherScreen) return;
      const indices = selected();
      if(!indices.length) return;
      panel.disabled = true;
      status.textContent = "입수 코드를 만들고 있습니다…";
      try{
        await fetcherExtract({mode,indices});
        status.textContent = "";
        fetcherStatus("④ Python 다운로드로 입수.py를 저장하고 PyCharm에서 실행하세요. 엑셀은 실행할 때 저장됩니다.");
      }catch(error){
        status.textContent = error.message;
      }finally{
        panel.disabled = false;
      }
    };
    refresh();
    group.append(list);
    if(items.length>1) group.append(all);
    group.append(make,status);
    panel.append(group);
  }
}

function fetcherRenderScreen(){
  $("fetcherOutputCsv").disabled = false;
  $("fetcherProductJoin").disabled = $("fetcherOutputCsv").getAttribute("aria-pressed") !== "true";
  const view = fetcherScreen;
  const root = $("fetcherScreen");
  const units = $("fetcherUnits");
  root.replaceChildren();
  units.replaceChildren();
  $("fetcherSourcePanel").replaceChildren();
  renderQuickExcel(view);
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
  const routeLabels = (view.route || []).filter(step=>step.kind==="menu").map(step=>step.label);
  if(routeLabels.length){
    const summary = node("div");
    summary.setAttribute("role","status");
    summary.id="fetcherMenuResult";
    summary.append(node("strong","선택한 메뉴 · "+routeLabels.join(" → ")));
    const counts=[view.api?"API 감지":"",view.request?"조회 조건 있음":"",
      view.tables?.length?"표 "+view.tables.length+"개":"",
      view.downloads?.length?"파일 "+view.downloads.length+"개":""].filter(Boolean);
    summary.append(node("p", counts.join(" · ") || "데이터를 찾지 못했습니다. 하위 메뉴 또는 조회 API 분석을 확인하세요."));
    if(view.url)summary.append(node("p",view.url));
    root.append(summary);
  }
  if(view.title) root.append(node("h4", view.title));
  if(view.trail?.length) root.append(node("p", "탐색 경로 · " + view.trail.join(" → ")));
  if(view.candidates?.length && !view.capture){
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
  }else if(view.api && !view.capture){
    const extra=node("details","");
    extra.append(node("summary","요청 정보"),node("p",(view.api.method || "GET")+" "+view.api.url));
    root.append(extra);
  }

  const hasWorkbook = view.downloads?.some(file => file.workbook);
  if(view.excel_buttons?.length || view.tables?.length || view.downloads?.length || view.api || view.request){
    const label = node("label", "입수 방식 ");
    const select = document.createElement("select");
    select.id = "fetcherSourceMode";
    select.append(new Option("자동 · API 우선 → 파일 → 표", "auto"));
    if(view.downloads?.length) select.append(new Option("파일 다운로드 사용", "file"));
    if(hasWorkbook) select.append(new Option("엑셀 원본 저장 · 여러 파일 선택 가능 (모든 시트, CSV 변환 안 함)", "workbook"));
    if(view.excel_buttons?.length){
      select.append(new Option("셀리늄 · 엑셀 버튼 클릭 (화면 기본 조건)", "excel_click"));
      const panel = node("div", "처음 열린 화면의 조건으로 받습니다. 저장할 버튼을 선택하세요.");
      panel.hidden = true;
      view.excel_buttons.forEach((button, index) => {
        const row = node("label", "");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.dataset.excelClick = index;
        row.append(check, (index + 1) + ". " + button.label);
        panel.append(row);
      });
      select.addEventListener("change", () => { panel.hidden = select.value !== "excel_click"; });
      root.append(panel);
    }
    if(view.tables?.length) select.append(new Option("HTML 표 → CSV", "html"));
    if(view.tables?.length) select.append(new Option("셀리늄 · das_common 표 전체 입수 (GET · CSV)", "selenium"));
    select.addEventListener("change", event => {
      if(event.isTrusted) select.dataset.changed="1";
      preferredFormat=select.value==="auto" && $("fetcherQuickMake") && $("fetcherQuickData").dataset.json==="true"?"json":"csv";
      const useBrowser = select.value === "selenium";
      if(useBrowser){
        for(const id of ["fetcherOutputCsv", "fetcherProductJoin"]){
          const expected = id === "fetcherProductJoin" ? "false" : "true";
          if($(id).getAttribute("aria-pressed") !== expected) $(id).click();
        }
        fetcherStatus("셀리늄 · 항목마다 조회해 CSV로 저장합니다. 실행 환경에 das_common.py가 필요합니다.");
      }
      $("fetcherProductJoin").disabled = useBrowser || $("fetcherOutputCsv").getAttribute("aria-pressed") !== "true";
      $("fetcherOutputCsv").disabled = useBrowser;
    });
    label.append(select);
    $("fetcherSourcePanel").append(label);
    if(view.via === "selenium" && !view.api && view.tables?.length){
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
      button.onclick = async () => {
        if($("fetcherDialog").dataset.mode === "valid" && validRecording) return;
        if($("fetcherGoBtn").disabled) return;
        const route = fetcherRouteSteps(menu.label, menu.action);
        const link=(menu.method||"GET").toUpperCase()==="GET" && !Object.keys(menu.fields||{}).length;
        button.disabled=true;
        button.textContent=menu.label+" · 여는 중…";
        try{
          await fetcherLoad(link
            ? {phase:"open",url:menu.action,route,quick_menu:true,show_chrome:$("fetcherChrome").checked}
            : {phase:"query",url:menu.action,method:menu.method,fields:menu.fields,route,quick_menu:(menu.method||"GET").toUpperCase()==="GET"});
        }catch(error){
          fetcherStatus(menu.label+" · "+error.message);
        }finally{
          button.disabled=false;
          button.textContent=menu.label;
        }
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
        const term = search.value.replace(/\s/g,"").toLowerCase();
        for(const button of box.children) button.hidden = !button.textContent.replace(/\s/g,"").toLowerCase().includes(term);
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
      const books = node("div", "저장할 엑셀 파일을 선택하세요.");
      books.hidden = true;
      view.downloads.forEach((file, index) => {
        if(!file.workbook) return;
        const row = node("label", "");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.dataset.workbook = index;
        row.append(check, choices.options[index].text);
        books.append(row);
      });
      root.append(books);
      source.onchange = () => {
        const original = source.value === "workbook";
        books.hidden = !original;
        label.hidden = original;
        if(original && !books.querySelector(":checked")){
          const first = books.querySelector('[data-workbook="' + choices.value + '"]') || books.querySelector("input");
          first.checked = true;
        }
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
      // A captured API belongs to the previous form values.
      const quick=$("fetcherQuickData");
      quick.dataset.formChanged="true";
      quick.hidden=true;
      const name = target.dataset.name;
      const product = view.products;
      if(name && (name === product?.field || (product?.flags && product.options.some(option => option.code === name)))){
        const all = $("fetcherAllItems");
        all.closest("details").open = true;
        all.setAttribute("aria-pressed", "false");
        all.textContent = "선택 항목만";
      }
      if(name && (target.type === "date" || Object.values(view.period?.roles || {}).includes(name))){
        const period = $("fetcherPeriodAll");
        period.closest("details").open = true;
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
      if(source && source.value !== "selenium"){
        source.value = "html";
        source.dispatchEvent(new Event("change",{bubbles:true}));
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
  fetcherValidCode = "";
  fetcherCodeName = "입수.py";
  $("fetcherCodeTitle").textContent = fetcherCodeName;
  $("fetcherValidResult").hidden = true;
  fetcherPlan = null;
  $("fetcherCode").textContent = "";
  $("fetcherLint").textContent = "";
  fetcherPaint();
}

// Keep the opened screen usable while the isolated worker checks dynamic requests.
const initialSources = new WeakMap();
async function fetcherAutoData(view, phase, serial, observedView = null){
  const box = $("fetcherQuickData");
  const current = ()=>serial === fetcherLoadSerial && view === fetcherScreen;
  box.replaceChildren();
  box.dataset.stale="false";
  box.dataset.formChanged="false";
  box.dataset.captured="false";
  box.hidden = false;
  const title = node("strong",view.title || "현재 화면");
  const status = node("p","");
  box.append(title,status);
  const fallbackText = ()=>view.downloads?.length || view.excel_buttons?.length ? "아래 파일을 선택하세요."
    : view.tables?.length ? "아래 표를 선택해 Python 코드를 만들 수 있습니다."
    : "관련 메뉴를 열거나 자료 자동 탐색을 사용하세요.";
  let fallback=fallbackText();
  let data = observedView || view;
  if(phase === "open" && !view.capture && $("fetcherAutoApi").checked){
    status.textContent = "조회 자료를 찾는 중입니다. 기다리지 않고 아래 항목을 고를 수도 있습니다.";
    try{
      const observed = await api("nocode-fetcher", {phase:"inspect_query",url:view.url,
        prior:view.route || [],topic:"",fields:{}});
      if(!current() || box.dataset.formChanged==="true") return;
      if(observed.capture || observed.report_controls?.length || (!view.api && observed.post_notice)) data = observed;
      if(observed !== data && !view.api && (observed.tables?.length || observed.downloads?.length || observed.excel_buttons?.length)) data=observed;
    }catch(error){
      if(!current()) return;
      if(!view.api){
        status.textContent = "자동 조회를 마치지 못했습니다. "+fallback+" "+error.message;
        return;
      }
    }
  }
  if(!current()) return;
  // The page can expose tables and download links only after the query.
  if(data!==view){
    if(!initialSources.has(view)){
      initialSources.set(view,{tables:view.tables,downloads:view.downloads,excel_buttons:view.excel_buttons});
    }
    const initial=initialSources.get(view);
    let refresh=false;
    for(const key of ["tables","downloads","excel_buttons"]){
      let next=data[key]?.length ? data[key] : initial[key];
      if(key==="downloads" && data.downloads?.length){
        const files=new Map();
        for(const file of [...(initial.downloads || []),...data.downloads]){
          const id=JSON.stringify([file.url,file.method || "GET",file.body || "",file.params || {}]);
          files.set(id,{...files.get(id),...file});
        }
        next=[...files.values()];
      }
      if(JSON.stringify(next)!==JSON.stringify(view[key])){
        view[key]=next;
        refresh=true;
      }
    }
    if(refresh){ fetcherRenderScreen(); fallback=fallbackText(); }
  }
  const controls = data.report_controls || [];
  const allGroups=new Map();
  const reportKey={url:view.url,controls};
  const fields=$("fetcherFields");
  if(fields && data.capture && controls.length && !fields.closest("details")){
    const extra=node("details","");
    extra.append(node("summary","원본 화면의 추가 조건"));
    fields.before(extra);
    extra.append(fields);
  }
  let stale = false;
  if(controls.length && !data.interactive){
    const form = node("div","");
    form.className="reportChoices";
    const choices = new Map();
    const changed = new Set(Object.keys(data.selectedInputs || {}));
    const search = node("button","선택 조건으로 검색");
    search.type = "button";
    search.className = "solid";
    search.id = "fetcherReportSearch";
    for(const group of controls){
      const row = node("label",group.label+" ");
      const select = document.createElement("select");
      select.setAttribute("aria-label",group.label);
      select.multiple=Boolean(group.multiple);
      if(!group.selected && !select.multiple) select.append(new Option("선택하세요",""));
      for(const opt of group.options) select.append(new Option(opt.label,opt.token));
      const radio = group.radio || group.key.startsWith("radio:");
      let optionBlock=null;
      if(select.multiple || radio){
        if(radio) select.value=group.selected;
        else for(const opt of select.options) opt.selected=group.selected.includes(opt.value);
        const checks=node("div","","reportOptions");
        for(const option of select.options){
          const label=node("label","");
          const input=document.createElement("input");
          if(!option.value) continue;
          input.type=radio?"radio":"checkbox";
          if(radio) input.name="report-"+group.key;
          input.value=option.value;
          input.checked=option.selected;
          input.onchange=()=>{
            option.selected=input.checked;
            select.onchange();
          };
          label.append(input,option.text);
          checks.append(label);
        }
        select.hidden=true;
        const block=node("div","");
        optionBlock=block;
        block.append(node("strong",group.label+(radio?"":" · 복수 선택")),checks);
        form.append(block);
        row.hidden=true;
      }else select.value = group.selected;
      select.onchange = ()=>{
        changed.add(group.key);
        stale = true;
        box.dataset.stale="true";
        status.textContent = "선택한 조건으로 미리보기를 갱신하세요.";
        box.querySelector("#fetcherQuickMake")?.remove();
        box.querySelector("#fetcherApiInfo")?.remove();
      };
      choices.set(group.key,select);
      row.append(select);
      if(data.probe_available && !select.multiple && !group.key.startsWith("year:") && group.options.length){
        const block=optionBlock || node("div","");
        block.className="seriesGroup";
        const label=node("label","","seriesAll");
        const toggle=document.createElement("input");
        toggle.type="checkbox";
        toggle.checked=Boolean(data.allGroups?.includes(group.key));
        toggle.onchange=()=>{
          status.textContent=toggle.checked?"상위 항목별로 가능한 하위 항목을 다시 확인합니다.":"현재 선택한 항목만 받습니다.";
          updateSettings();
        };
        label.append(toggle,"모두 받기");
        allGroups.set(group.key,toggle);
        block.append(row,label);
        form.append(block);
      }else form.append(row);
    }
    const allKeys=()=>[...allGroups].filter(([,e])=>e.checked).map(([key])=>key);
    search.onclick = async ()=>{
      if(!current()) return;
      const report_choices = Object.fromEntries([...choices].filter(([key,el])=>changed.has(key) && (el.multiple || el.value))
        .map(([key,el])=>[key,el.multiple?[...el.selectedOptions].map(o=>o.value):el.value]));
      search.disabled = true;
      box.dataset.stale="true";
      for(const el of form.querySelectorAll("select,input")) el.disabled = true;
      stale = true;
      box.querySelector("#fetcherQuickMake")?.remove();
      box.querySelector("#fetcherApiInfo")?.remove();
      status.textContent = "선택한 조건으로 검색하고 요청 주소를 확인하고 있습니다…";
      try{
        const result = await api("nocode-fetcher",{phase:"inspect_query",url:view.url,
          prior:view.route || [],topic:"",fields:{},report_choices});
        result.selectedInputs=report_choices;
        result.allGroups=allKeys();
        if(current()) {await fetcherAutoData(view,"selected",serial,result); updateSettings();}
      }catch(error){
        if(current()) status.textContent = error.message;
      }finally{
        search.disabled = false;
        for(const el of form.querySelectorAll("select,input")) el.disabled = false;
      }
    };
    form.append(search);
    box.append(form);
    if(!data.selectedInputs && data.probe_available){
      api("nocode-fetcher",{phase:"recall",...reportKey}).then(saved=>{
        if(!current() || !saved.choices || !form.isConnected || stale) return;
        const restore=node("button","지난번 선택 불러오기");
        restore.type="button";
        restore.onclick=async ()=>{
          restore.disabled=true;
          status.textContent="지난번 조건으로 새 자료를 조회하고 있습니다…";
          try{
            const result=await api("nocode-fetcher",{phase:"inspect_query",url:view.url,
              prior:view.route||[],report_choices:saved.choices});
            if(!current() || stale || !form.isConnected) return;
            result.selectedInputs=saved.choices;
            result.allGroups=saved.all;
            await fetcherAutoData(view,"selected",serial,result);
            if(!saved.years && $("fetcherFiscalField")) $("fetcherFiscalField").value="";
            if(saved.format==="csv") preferredFormat="csv";
            updateSettings();
          }catch(error){status.textContent=error.message;}
          finally{restore.disabled=false;}
        };
        form.append(restore);
      }).catch(()=>{});
    }
  }
  if(!data.api || (phase === "selected" && !data.query_clicked && !data.query_on_change)){
    if(phase==="selected") box.dataset.stale="true";
    const reason = data.post_notice || (data.query_clicked===false ? "검색 버튼이나 조건 변경 후 수치 응답을 찾지 못했습니다." :
      phase==="selected" ? "선택한 조건의 수치 응답을 확인하지 못했습니다." : "");
    status.textContent = [reason, fallback].filter(Boolean).join(" ");
    return;
  }
  const candidates = data.candidates?.length ? data.candidates : [data.api];
  status.textContent = data.capture ? "수치 데이터를 찾았습니다. 조회 당시 조건 1건만 저장합니다."
    : "데이터 주소를 찾았습니다. 실제 응답과 수집 기간은 실행 후 확인하세요.";
  const pick = document.createElement("select");
  pick.setAttribute("aria-label","받을 자료");
  candidates.forEach((candidate,i)=>{
    const label = candidate.columns?.join(" · ") || candidate.url.split("?")[0].split("/").pop();
    const kind = /json/i.test(candidate.media || "") ? "JSON" : /html/i.test(candidate.media || "") ? "HTML 표" : candidate.media || "API";
    pick.append(new Option((i+1)+". "+kind+" · "+label,i));
  });
  if(candidates.length>1){
    const label=node("label","받을 자료 · "+candidates.length+"개 중 선택");
    label.append(pick);
    box.append(label);
  }
  else if(!candidates[0].preview?.length && candidates[0].columns?.length) box.append(node("p",candidates[0].columns.join(" · ")));
  const make = node("button","입수.py 만들기");
  make.type = "button";
  make.className = "solid";
  make.id = "fetcherQuickMake";
  make.onclick = async ()=>{
    if(stale || !current() || $("fetcherGoBtn").disabled || box.hidden) return;
    make.disabled = true;
    let timer;
    const disabled=[];
    try{
      const screen = {...data,api:candidates[Number(pick.value)],via:"api"};
      const field=$("fetcherFiscalField")?.value;
      const axes=[...allGroups].filter(([,e])=>e.checked).map(([key])=>key);
      let checked;
      if(data.probe_available && data.capture && (field || axes.length)){
        const started=Date.now();
        const tick=()=>{status.textContent="조회 조건과 실제 응답을 비교하고 있습니다 · "+Math.floor((Date.now()-started)/1000)+"초";};
        tick();
        timer=setInterval(tick,1000);
        box.setAttribute("aria-busy","true");
        for(const el of [...box.querySelectorAll("input,select,button"),...$("fetcherSettings").querySelectorAll("input,select,button")]){
          if(!el.disabled){disabled.push(el);el.disabled=true;}
        }
        checked=await api("nocode-fetcher",{phase:"inspect_query",url:view.url,prior:view.route||[],
          report_choices:data.selectedInputs||{},verify:{api:screen.api,field,all:axes}});
        if(!current() || stale || !make.isConnected) return;
        if(!checked.verified_rows?.length) throw Error("자료를 확인하지 못했습니다. 다시 검색하세요.");
      }
      await fetcherExtract({mode:"auto",screen,serial,fiscalField:field,checked});
      if(current() && controls.length && data.capture && data.probe_available){
        status.textContent="코드를 만들었습니다. 조건을 바꾸면 다시 확인합니다.";
        api("nocode-fetcher",{phase:"remember",...reportKey,format:preferredFormat,years:Boolean(field),all:axes}).catch(()=>{});
      }
    }catch(error){
      if(current()){
        status.textContent = error.message+" "+fallback;
        status.scrollIntoView({block:"nearest"});
      }
    }finally{
      clearInterval(timer);
      box.removeAttribute("aria-busy");
      make.disabled = false;
      for(const el of disabled) el.disabled=false;
      if(current() && make.isConnected) updateSettings();
    }
  };
  const info = node("div","");
  info.id = "fetcherApiInfo";
  function describe(){
    const candidate = candidates[Number(pick.value)];
    const type = /json/i.test(candidate.media || "") ? "JSON" : /html/i.test(candidate.media || "") ? "HTML 표" : "데이터";
    make.textContent = type+" · "+(candidate.method || "GET")+" 요청으로 입수.py 만들기";
    if(data.capture) status.textContent = data.interactive ? "브라우저에서 직접 조회한 조건 한 건을 사용합니다." : data.query_on_change ? "조건 변경으로 받은 응답입니다. 선택한 조건 1건을 저장합니다." : "조회 당시 조건 1건만 저장합니다.";
    const matches = Object.entries(candidate.year_fields || {});
    const year = matches.map(([value,keys])=>keys.join(", ")+" = "+value).join(" · ");
    info.replaceChildren();
    box.dataset.captured=String(Boolean(data.capture));
    box.dataset.json=String(/json/i.test(candidate.media || "application/json"));
    if(candidate.preview?.length && candidate.columns?.length){
      const grid=node("table","");
      for(const [index,values] of [candidate.columns,...candidate.preview].entries()){
        const line=node("tr","");
        for(const v of values) line.append(node(index?"td":"th",String(v)));
        grid.append(line);
      }
      const scroll=node("div","","reportPreview");
      scroll.append(grid);
      info.append(node("h4","자료 미리보기 · 조회 표본"),scroll);
    }
    const groups = controls.filter(g=>g.key.startsWith("year:"));
    if(groups.length && !year) info.append(node("p","연도별 요청을 확인하지 못해 선택한 조건만 받습니다."));
    if(data.capture && groups.length===1 && !data.interactive){
      const group = groups[0];
      const yearOf = option=>option?.year || option?.label.slice(0,4);
      const currentYear = yearOf(group.options.find(o=>o.token===group.selected));
      const names = (candidate.year_fields?.[currentYear] || []).filter(k=>/^(params|json)\./.test(k));
      const count = new Set(group.options.map(yearOf)).size;
      if(count>1 && names.length){
        const repeat = document.createElement("select");
        repeat.id = "fetcherFiscalField";
        repeat.dataset.count=count;
        repeat.setAttribute("aria-label","회계연도 반복");
        for(const key of names){
          const suffix=names.length>1?" · "+key:"";
          repeat.append(new Option("전체 회계연도 "+count+"개"+suffix,key));
        }
        repeat.append(new Option("선택한 "+currentYear+"년만",""));
        if(names.length!==1) repeat.value="";
        const update = ()=>{
          status.textContent = repeat.value ? "전체 회계연도 "+count+"개를 각각 조회합니다. 다른 조건은 유지합니다."
            : "선택한 연도 한 건만 저장합니다. 전체 연도를 받으려면 반복할 항목을 선택하세요.";
        };
        repeat.onchange = ()=>{update(); updateSettings();};
        const period=node("label","받을 기간","seriesPeriod");
        period.append(repeat);
        info.prepend(period);
        update();
      }else status.textContent = "한 건만 생성할 수 있습니다. 연도 옵션과 요청 본문을 확인하세요.";
    }
    const details = node("details","");
    details.append(node("summary","요청 주소와 전송 조건 보기"),node("p",(candidate.method || "GET")+" "+candidate.url),node("pre",JSON.stringify(candidate.json || candidate.params || {},null,2)));
    if(year) details.append(node("p","연도와 일치하는 요청 값 · "+year));
    info.append(details);
  }
  const recommend = ()=>{
    const source=$("fetcherSourceMode");
    const json=box.dataset.json==="true";
    if(source && source.value==="selenium" && view.via==="selenium" && !view.api && data.capture && !source.dataset.changed){
      source.value="auto";
      source.dispatchEvent(new Event("change"));
    }
    if(source) source.options[0].text=json?"자동 · JSON API 우선":"자동 · API 우선 → 파일 → 표";
    if(!source || source.value==="auto"){
      preferredFormat=json && data.capture && candidates[Number(pick.value)].media ? "json":"csv";
    }
  };
  pick.onchange = ()=>{describe(); recommend(); updateSettings();};
  describe();
  box.append(info,make);
  if(data.capture && current()) $("fetcherUrlStatus").textContent="조회 성공 · 아래에서 자료를 확인하세요."+(view.downloads?.length?" 원본 파일도 선택할 수 있습니다.":"");
  recommend();
}

let fetcherLoadSerial=0;
async function fetcherLoad(body, preserveForm=false){
  const serial=++fetcherLoadSerial;
  customsPanel.open=false;
  $("fetcherCustomsMake").disabled=true;
  fetcherResetResult();
  $("fetcherFailure").textContent = "";
  $("fetcherFallback").open = false;
  const info=$("fetcherUrlStatus");
  const go=$("fetcherGoBtn");
  const last=body.route?.at(-1);
  const menuName=last?.kind==="menu"?last.label:"";
  const start=Date.now();
  const activeMenu = menuName && [...$("fetcherScreen").querySelectorAll(".fetcherMenus button")]
    .find(button=>button.disabled && button.textContent===menuName+" · 여는 중…");
  const update=()=>{
    if(serial!==fetcherLoadSerial)return;
    if(activeMenu) activeMenu.textContent=menuName+" · "+Math.floor((Date.now()-start)/1000)+"초 경과";
    if(body.interactive){
      info.textContent="별도 브라우저에서 공개 자료를 조회한 뒤 ‘선택 완료’를 누르세요. 남은 시간 약 "+Math.max(0,90-Math.floor((Date.now()-start)/1000))+"초";
      return;
    }
    info.textContent=(menuName?menuName+" · ":"")+"공개 화면 조회 중 · "+Math.floor((Date.now()-start)/1000)+"초 경과";
  };
  info.style.color="#1d4ed8";
  $("fetcherInteractive").disabled=true;
  go.disabled=true;
  go.textContent="조회 중…";
  $("fetcherDeepMenu")?.remove();
  function offerDetailedMenu(){
    if(!body.quick_menu) return;
    const retry = node("button","상세 조회 · "+menuName+" (최대 100초)");
    retry.type="button";
    retry.id="fetcherDeepMenu";
    retry.onclick=()=>fetcherLoad({...body,quick_menu:false,show_chrome:false})
      .catch(error=>fetcherStatus(error.message));
    $("fetcherScreen").after(retry);
  }
  update();
  const timer=setInterval(update,1000);
  const previous=fetcherScreen;
  $("fetcherQuickExcel").hidden = true;
  $("fetcherQuickData").hidden = true;
  $("fetcherQuickData").dataset.stale="false";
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
    if(menuName && body.phase==="open") $("fetcherUrl").value=result.url||body.url;
    const samePage=menuName && previous && previous.url===result.url &&
      ["title","tables","downloads","request","api","menus"].every(key=>JSON.stringify(previous[key])===JSON.stringify(result[key]));
    if(menuName && (samePage || !(result.api || result.tables?.length || result.downloads?.length || result.request))){
      const summary=$("fetcherMenuResult");
      if(summary){
        if(samePage)summary.append(node("p","이전 화면과 같은 결과입니다. 선택한 메뉴의 자료인지 확인하세요."));
        const inspect=node("button","이 메뉴의 조회 API 분석");
        inspect.type="button";
        inspect.onclick=()=>{
          if($("fetcherGoBtn").disabled)return;
          fetcherLoad({phase:"inspect_query",url:previous.url,topic:menuName,prior:previous.route||[],fields:{}})
            .catch(error=>fetcherStatus(error.message));
        };
        summary.append(inspect);
      }
    }
    info.textContent=[menuName,result.preview_status,"조회 완료 · 아래 메뉴와 표를 확인하세요."].filter(Boolean).join(" · ");
    info.style.color="#047857";
    const quick = $("fetcherQuickExcel");
    if(!quick.hidden) info.textContent = [menuName,"엑셀을 찾았습니다. 아래에서 선택하면 입수 방식은 자동으로 정해집니다."].filter(Boolean).join(" · ");
    offerDetailedMenu();
    updateSettings();
    fetcherAutoData(result,body.quick_menu ? "open" : body.phase,serial).finally(()=>{
      if(serial===fetcherLoadSerial) updateSettings();
    });
    $("fetcherQuickData").scrollIntoView({block:"nearest"});
    fetcherStatus(samePage ? menuName+" · 이전 화면과 동일합니다. 조회 API 분석을 확인하세요." : menuName ? menuName+" · 조회 완료" : (result.notes || [])[0] || "화면을 불러왔습니다.");
  }catch(error){
    if(serial === fetcherLoadSerial){
      info.style.color="#b91c1c";
      info.textContent=error.message.includes("PYNOTE_FETCHER_ONLINE")
        ?"공개 URL 조회 OFF · Anaconda Prompt에서 set PYNOTE_FETCHER_ONLINE=1 입력 후 PyNote를 다시 시작하세요."
        :(menuName?menuName+" · ":"")+"조회 실패 · "+error.message;
      $("fetcherFailure").textContent = error.message;
      if(body.quick_menu){
        info.textContent+=" 이전 화면을 유지합니다. 다른 메뉴를 선택하거나 상세 조회를 누르세요.";
        offerDetailedMenu();
      }else $("fetcherFallback").open = true;
      info.scrollIntoView({block:"nearest"});
      throw error;
    }
  }finally{
    clearInterval(timer);
    if(serial === fetcherLoadSerial){
      $("fetcherInteractive").disabled=false;
      $("fetcherInteractive").hidden=false;
      go.disabled=false;
      $("fetcherCustomsMake").disabled=false;
      go.textContent="자료 찾기";
      $("fetcherDiscover").disabled = $("fetcherInspect").disabled = false;
      $("fetcherExtractBtn").disabled = !fetcherScreen || !!(menuName && fetcherScreen===previous);
      $("fetcherQueryBtn").disabled = !fetcherScreen?.request;
    }
  }
}

async function fetcherFinance(product){
  $("fetcherGoBtn").disabled=false;
  $("fetcherCustomsMake").disabled=false;
  $("fetcherGoBtn").textContent="자료 찾기";
  $("fetcherUrlStatus").textContent="";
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

const customsPanel = $("fetcherCustoms");
const saveLabel = $("fetcherOut").closest("label");
const saveContainer = saveLabel.parentElement;
customsPanel.ontoggle = () => {
  // 두 입수 방식에서 같은 저장 경로와 입력값을 유지합니다.
  (customsPanel.open ? $("fetcherCustomsPath") : saveContainer).prepend(saveLabel);
  updateSettings();
};
$("fetcherUrl").addEventListener("input", event => {
  if(form.dataset.mode === "acquire"){
    customsPanel.open = /^(?:https?:\/\/)?(?:www\.)?tradedata\.go\.kr\/cts\/index\.do(?:[?#].*)?$/i.test(event.target.value.trim());
  }
});
for(let year=2000; year<=new Date().getFullYear(); year++){
  $("fetcherCustomsStart").add(new Option(year, year));
  $("fetcherCustomsEnd").add(new Option(year, year));
}
customsPanel.onchange = () => {
  $("fetcherCustomsRange").hidden = $("fetcherCustomsSample").checked;
};
$("fetcherCustomsMake").onclick = () => {
  const customs = $("fetcherCustomsSample").checked
    ? {sample:true, trade:"export", start:2000, end:2000}
    : {sample:false, trade:$("fetcherCustomsTrade").value,
       start:Number($("fetcherCustomsStart").value), end:Number($("fetcherCustomsEnd").value) || null};
  if(customs.end && customs.end < customs.start){
    $("fetcherCustomsEnd").focus();
    return fetcherStatus("끝 연도는 시작 연도와 같거나 이후여야 합니다.");
  }
  makeCustoms(customs).catch(error => fetcherStatus(error.message));
};

async function makeCustoms(customs){
  const serial = ++fetcherLoadSerial;
  const screen = {url:"https://www.tradedata.go.kr/cts/index.do"};
  fetcherStatus("관세청 지역별 실적 입수 코드를 만드는 중…");
  const made = await api("nocode-fetcher", {
    phase:"screen", source_mode:"customs_region", screen, customs,
    job:$("fetcherJob").value.trim(), save_path:$("fetcherOut").value.trim(), generate_mode:"acquire"
  });
  if(serial !== fetcherLoadSerial || form.dataset.mode !== "acquire") return;
  fetcherAlternative = "";
  showScreenCode(made, screen, null, customs);
}

async function fetcherExtract(quick = null){
  fetcherAlternative = "";
  if(!fetcherScreen) throw new Error("먼저 이동으로 화면을 여세요.");
  const requestSerial=fetcherLoadSerial;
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
  const sourceMode = quick?.mode || $("fetcherSourceMode")?.value || "auto";
  const workbooks = quick?.mode === "workbook" ? quick.indices
    : sourceMode === "workbook" && $("fetcherDownloadChoice")
    ? [...$("fetcherScreen").querySelectorAll("[data-workbook]:checked")].map(el => Number(el.dataset.workbook))
    : undefined;
  if(workbooks && !workbooks.length) throw new Error("저장할 엑셀 파일을 선택하세요.");
  const downloadIndex = workbooks?.[0] ?? Number($("fetcherDownloadChoice")?.value || 0);
  const download = fetcherScreen.downloads?.[downloadIndex];
  const target = quick?.screen || fetcherScreen;
  const route = [...(target.route || [])];
  if(download && !(target.api && sourceMode === "auto") && !["selenium","excel_click","html"].includes(sourceMode) && !route.some(step => step.kind === "file" || step.kind === "popup")){
    route.push({kind: download.popup_label ? "popup" : "file", label: download.popup_label || download.label || "파일", url: download.url || ""});
  }
  fetcherStatus("클릭한 조건으로 코드를 만드는 중…");
  const made = await api("nocode-fetcher", {
    phase:"screen",
    screen:{...target, route},
    job:$("fetcherJob").value.trim(),
    save_path:$("fetcherOut").value.trim(),
    units,
    products,
    fields:values,
    download:downloadIndex, workbooks,
    excel_clicks:quick?.mode === "excel_click" ? quick.indices : [...$("fetcherScreen").querySelectorAll("[data-excel-click]:checked")].map(el => Number(el.dataset.excelClick)),
    source_mode:sourceMode,
    fiscal_field:quick?.fiscalField, verified_rows:quick?.checked?.verified_rows,
    product_mode:$("fetcherProductJoin").getAttribute("aria-pressed") === "true" ? "join" : "each",
    period_mode:$("fetcherPeriodAll").getAttribute("aria-pressed") === "true" ? "all" : "current",
    save_mode:$("fetcherSaveYear").getAttribute("aria-pressed") === "true" ? "year" : $("fetcherSaveItem").getAttribute("aria-pressed") === "true" ? "item" : "one",
    output:$("fetcherOutputCsv").getAttribute("aria-pressed") === "true" ? "csv" : "json",
    generate_mode:quick ? "acquire" : $("fetcherGenerateMode").value,
    selector:picked ? picked.dataset.selector : ""
  });
  if(requestSerial!==fetcherLoadSerial || (quick?.serial != null && quick.serial !== fetcherLoadSerial)) return;
  showScreenCode(made, target, quick);
}

function showScreenCode(made, target, quick, customs = null){
  fetcherFromScreen = true;
  fetcherCode = made.code;
  fetcherCodeName = made.filename === "검수_입수.py" ? "검수_입수.py" : "입수.py";
  $("fetcherCodeTitle").textContent = fetcherCodeName;
  fetcherValidCode = made.valid_code || "";
  $("fetcherValidCode").textContent = fetcherValidCode;
  $("fetcherValidResult").hidden = !fetcherValidCode;
  $("fetcherCode").textContent = made.code;
  const calls = typeof made.calls === "string" ? made.calls : made.calls+"건";
  $("fetcherLint").textContent = `정적 검사 ${made.lint} · 기본 요청 ${calls} · ${made.csv_name}`;
  if(quick?.checked) $("fetcherLint").textContent+=" · 실제 조회 "+quick.checked.probes+"회 비교 완료";
  fetcherPlan = {kind:made.kind, quick, customs, method:made.method, url:made.url || target.url, output:made.output, fiscal_field:made.fiscal_field, fiscal_years:made.fiscal_years, calls:made.calls, notes:made.notes || [], secrets:[], columns:[], rows:[], loops:[], tables:customs ? [] : fetcherScreen.tables || []};
  fetcherPaint();
  fetcherShow(5);
  fetcherStatus(made.csv_name + " 저장 코드 완성 · Python 다운로드 후 PyCharm에서 실행하세요.");
}

$("fetcherDiscover").onclick = () => {
  fetcherLoad({phase:"discover", url:$("fetcherUrl").value.trim(), topic:$("fetcherTopic").value.trim()})
    .catch(error => fetcherStatus(error.message));
};
$("fetcherInteractive").onclick=()=>{
  const url=$("fetcherUrl").value.trim();
  if(!url) return $("fetcherUrl").focus();
  fetcherLoad({phase:"inspect_query",url,interactive:true}).catch(error=>fetcherStatus(error.message));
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
  const input=$("fetcherUrl");
  let url=input.value.trim();
  if(/^[^\s/:]+\.[^\s/:]+(?::\d+)?(?:[/?#]|$)/.test(url))url="https://"+url;
  try{
    const parsed=new URL(url);
    if(!["http:","https:"].includes(parsed.protocol)||parsed.username||parsed.password)throw Error();
  }catch{
    const info=$("fetcherUrlStatus");
    info.style.color="#b91c1c";
    info.textContent="공개 웹 주소를 입력하세요. 예시 https://example.com/page";
    input.focus();
    return;
  }
  input.value=url;
  fetcherScreen = null;
  preferredFormat="csv";
  fetcherRenderScreen();
  updateSettings();
  fetcherLoad({phase:"open", url, show_chrome:$("fetcherChrome").checked, route:[{kind:"open", label:"시작 화면", url}]}).catch(error => fetcherStatus(error.message));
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
$("fetcherExtractBtn").onclick = buildSelected;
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
  if(preferredFormat!=="xlsx") preferredFormat=raw?"json":"csv";
  fetcherStatus(raw ? "JSON 응답을 연월_항목_옵션별로 저장합니다. HTML 표는 CSV로 합칩니다." : "CSV 저장 방식을 선택하세요.");
};

function fetcherSaveMode(mode){
  $("fetcherSplit").value=mode;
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
  element.dataset.text = (meta.label || element.textContent || "").trim();
  element.dataset.frames = JSON.stringify(meta.frames || []);
  element.dataset.popup = meta.popup ? JSON.stringify(meta.popup) : "";
  element.dataset.record = meta.kind === "select" ? "select" : "click";
  element.addEventListener(element.dataset.record === "select" ? "change" : "click", () => {
    if($("fetcherDialog").dataset.mode !== "valid" || !validRecording) return;
    validRecord({
      call: element.dataset.record === "select" ? "select_dropdown_by_value" : "click_element",
      by: element.dataset.by,
      identifier: element.dataset.identifier,
      text: element.dataset.text,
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

function fetcherMode(mode){
  if(mode === "valid") customsPanel.open=false;
  $("fetcherDialog").dataset.mode = mode;
  $("fetcherAcquire").setAttribute("aria-pressed", mode === "acquire" ? "true" : "false");
  $("fetcherValidMode").setAttribute("aria-pressed", mode === "valid" ? "true" : "false");
  fetcherStatus(mode === "valid" ? "정지 상태입니다. 이동한 뒤 재생을 누르면 클릭이 process()에 들어갑니다." : "입수 화면입니다. 조건을 고르고 추출하면 process()가 만들어집니다.");
}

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

})();
