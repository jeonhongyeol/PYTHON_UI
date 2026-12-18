"use strict";
const fetcherKinds = {api:"API 요청", html:"HTML 표", json:"JSON", xml:"XML", csv:"CSV 파일", xlsx:"Excel 파일"};
let fetcherPlan = null;
let fetcherStep = 1;
let fetcherCode = "";
let fetcherFile = null;

function fetcherShow(step){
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
  $("fetcherSideCalls").textContent = (plan.calls || 1) + "건";
  $("fetcherSideSecrets").textContent = (plan.secrets || []).map(item => item.header).join(", ") || "없음";
  $("fetcherNotes").replaceChildren(...(plan.notes || []).slice(0, 6).map(note => node("li", note)));
  $("fetcherResponse").disabled = plan.kind !== "api";
  $("fetcherMode").textContent = `${fetcherKinds[plan.kind] || plan.kind} · ${plan.method || "GET"} ${plan.url || "주소 없음"} · 출력 CSV`;
  if([...$("fetcherResponse").options].some(option => option.value === plan.response_kind)) $("fetcherResponse").value = plan.response_kind;
  const table = $("fetcherTable");
  const current = table.value;
  table.replaceChildren(new Option("자동", ""), ...(plan.tables || []).map(item => new Option(`${item.selector} · ${item.rows}행`, item.selector)));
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
  $("fetcherRequest").focus();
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
    fetcherStatus(file.name + "을 읽었습니다.");
    return;
  }
  $("fetcherSample").value = await file.text();
  fetcherStatus(file.name + " 내용을 표본에 넣었습니다.");
};
$("fetcherNext").onclick = async () => {
  try{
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
