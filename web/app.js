"use strict";
let diagnosticNames=new Set();
const $ = id => document.getElementById(id);
const icons = {
  plus:"M12 5v14M5 12h14",up:"M12 20V4m-7 7 7-7 7 7",arrow:"m9 6 6 6-6 6",
  code:"m7 6-6 6 6 6m10-12 6 6-6 6M14 4l-4 16",
  chat:"M21 13a6 6 0 0 1-6 6H9l-6 3V9a6 6 0 0 1 6-6h6a6 6 0 0 1 6 6ZM8 9h8m-8 4h5",
  folder:"M2 7V5a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM2 10h20",
  stack:"m12 2 10 5-10 5L2 7Zm-10 10 10 5 10-5M2 17l10 5 10-5",
  server:"M3 3h18v7H3zM3 14h18v7H3zM7 6.5h.5M7 17.5h.5",
  lock:"M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
  menu:"M3 6h18M3 12h18M3 18h18",search:"M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Zm-2 6 5 5",
  check:"m8 12 3 3 5-6M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Z",
  settings:"M3 6h4m4 0h10M3 18h10m4 0h4M11 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm6 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM3 12h10m4 0h4m-4 0a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z"
};
document.querySelectorAll("[data-i]").forEach(i=>{
  i.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[i.dataset.i]}"/></svg>`;
});
function node(tag, text, cls=""){
  const el=document.createElement(tag);
  el.textContent=text;
  el.className=cls;
  return el;
}
let toastTimer;
function notice(text){
  $("toast").textContent=text;
  $("toast").hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$("toast").hidden=true,4800);
}
const webPrefix=["/SITE_GUIDE/web/PYTHON_UI", "/SITE_GUIDE/PYTHON_UI", "/PYNOTE"]
  .find(prefix=>location.pathname.startsWith(prefix+"/"))||"";
function apiBase(){
  if(webPrefix)return webPrefix;
  const local=location.hostname==="127.0.0.1"||location.hostname==="localhost";
  if(location.protocol.startsWith("http")&&local) return "";
  const port=String(window.PYNOTE_PORT||8731);
  return window.PYNOTE_LOOPBACK||("http://127.0.0.1:"+port);
}
const API=apiBase();
async function api(route, body={}){
  let response,data;
  try{response=await fetch(API+"/api/"+route,{method:"POST",headers:{"Content-Type":"application/json","X-PyNote":"1"},body:JSON.stringify(body)});}
  catch{throw codedError("로컬 서버에 연결할 수 없습니다.",{code:606,title:"로컬 서버 연결 오류",action:route,hint:"PyNote 서버 실행 상태를 확인하세요."});}
  try{data=await response.json();}catch{throw codedError("서버 응답 형식이 올바르지 않습니다.",{code:699,title:"서버 응답 오류",action:route});}
  if(!response.ok)throw codedError(data.error||"서버 오류",data.error_info||{code:response.status===403?607:699,title:"서버 요청 오류",action:route});
  return data;
}
function codedError(message,info){const error=new Error(message);error.info=info;return error;}
function errorPanel(info,message=""){
  const panel=node("div","","chatErrorPanel");
  panel.append(node("strong",`오류코드 ${info.code||699} · ${info.title||"처리 오류"}`));
  if(message)panel.append(node("div",message,"errorDetail"));
  const context=[info.action&&"기능: "+info.action,info.exception&&"예외: "+info.exception,info.location&&"위치: "+info.location].filter(Boolean).join(" · ");
  if(context)panel.append(node("small",context));
  if(info.hint)panel.append(node("div",info.hint,"errorHint"));
  const copy=node("button","오류 정보 복사");copy.type="button";
  copy.onclick=async()=>{try{await navigator.clipboard.writeText([`PyNote 오류코드 ${info.code||699} · ${info.title||"처리 오류"}`,message,context,info.hint].filter(Boolean).join("\n"));copy.textContent="복사 완료";}catch(e){notice(e.message);}};
  panel.append(copy);return panel;
}
window.addEventListener("unhandledrejection",e=>notice(e.reason?.info?`오류코드 ${e.reason.info.code} · ${e.reason.message}`:String(e.reason?.message||e.reason)));
const aside=document.querySelector("aside");
function view(id){
  document.querySelectorAll("section").forEach(section=>section.hidden=section.id!==id);
  document.querySelectorAll("nav button").forEach(btn=>{
    btn.classList.toggle("active",btn.dataset.view===id);
    if(btn.dataset.view===id) $("title").textContent=btn.textContent;
  });
  aside.classList.remove("show");
  if(id==="files") search();
  if(id==="learn"){refresh();loadRecipes();}
  if(id==="studio") engineStatus();
}
document.querySelectorAll("[data-view]").forEach(btn=>btn.onclick=()=>view(btn.dataset.view));
$("menu").onclick=()=>aside.classList.toggle("show");
document.addEventListener("click",e=>{
  if(!aside.contains(e.target)&&!$("menu").contains(e.target)) aside.classList.remove("show");
});
let recipeSerial=0, recipeModule="", recipeRevision="";
function recipeFunctionSource(reference){
  const match=reference.match(/^(.*):(\d+)$/);
  const details=node("details","");
  const summary=node("summary",reference);
  const result=node("div","");
  details.append(summary,result);
  if(!match)return details;
  const [,path,line]=match;
  let loaded=false;
  details.ontoggle=async()=>{
    if(!details.open||loaded)return;
    loaded=true;
    result.textContent="함수 원문을 읽는 중…";
    try{
      const data=await api("common-function-source",{path,line:Number(line)});
      summary.textContent=path+" · "+data.name+"() · "+data.start+"~"+data.end+"행";
      result.replaceChildren();
      if(data.code)result.append(makeCodePanel(data.code,"python",true,false));
      else result.textContent=data.notice;
    }catch(error){result.textContent=error.message;}
  };
  return details;
}
async function loadRecipes(){
  const serial=++recipeSerial;
  const fresh=$("newProjectRecipes").checked;
  recipeModule="";
  $("recipesDownload").hidden=!fresh;
  $("recipesDownload").disabled=true;
  $("recipeList").replaceChildren();
  $("recipeSummary").textContent="기관별 사용 내역 확인 중…";
  try{
    const data=await api("common-recipes",{role:$("recipeRole").value,new_project:fresh});
    if(serial!==recipeSerial)return;
    recipeModule=data.module||"";
    $("recipesDownload").disabled=!recipeModule;
    $("recipeSummary").textContent=data.items.length?data.items.length+"개 코드 샘플 · 펼쳐서 사용 예시와 근거 확인":"이 구분에서 확인된 공통 함수가 없습니다. 학습 완료 후 목록을 갱신하세요.";
    for(const item of data.items){
      const box=node("details","");
      box.append(node("summary",item.label+" · "+item.agencies+"개 기관 / "+item.files+"개 파일"));
      box.append(node("small","대표 위치 · "+item.sources.join(" · ")));
      if(item.body){
        for(const reference of item.sources)box.append(recipeFunctionSource(reference));
        box.addEventListener("toggle",()=>{
          const first=box.querySelector("details");
          if(box.open&&first&&!box.querySelector("details[open]"))first.open=true;
        },{once:true});
        $("recipeList").append(box);
        continue;
      }
      for(const [label,code] of [["샘플",item.direct],["신규 모듈 사용",item.example],["함수 정의",item.definition]]){
        if(!code)continue;
        const copy=node("button",label+" 복사");
        copy.type="button";
        copy.onclick=async()=>{await navigator.clipboard.writeText(code);notice("복사했습니다.");};
        box.append(copy,node("pre",code));
      }
      $("recipeList").append(box);
    }
  }catch(error){
    if(serial===recipeSerial)$("recipeSummary").textContent=error.message;
  }
}
$("newProjectRecipes").onchange=loadRecipes;
$("recipeRole").onchange=loadRecipes;
$("recipesRefresh").onclick=loadRecipes;
$("recipesDownload").onclick=()=>{if(recipeModule)downloadFile("pynote_common.py",recipeModule,"text/plain;charset=utf-8");};
let statusTimer,initialized=false;
async function refresh(){
  clearTimeout(statusTimer);
  const data=await api("status");
  diagnosticNames=new Set(data.diagnostic_names||[]);
  if(data.startup_warning&&!initialized)notice(data.startup_warning);
  const s=data.stats;
  if(!data.busy&&recipeRevision!==s.updated){
    recipeRevision=s.updated;
    if(!$("learn").hidden&&!$("legacy").hidden)loadRecipes();
  }
  document.querySelectorAll(".path").forEach(el=>{
    el.textContent=data.root+"/";
    el.title=data.root;
  });
  const healthy=data.health&&data.health.ok;
  $("state").textContent=data.busy?"학습 중 · 질문 가능":data.error?"학습 오류":healthy?`오프라인 · v${data.health.version}`:"점검 필요";
  if(!modelTouched&&data.model_installed&&data.model&&[...$("chatModel").options].some(option=>option.value===data.model))$("chatModel").value=data.model;
  showActiveModel(data);
  updateQuickModel();
  $("state").title=data.health?`프로그램 ${data.health.program_mb}MB · GGUF 제외`:"";
  $("contextCount").textContent=data.busy?`${data.progress}개 확인 중`:s.updated?`${s.python+s.json+s.csv}개 파일`:"학습 설정";
  $("stats").replaceChildren(...Object.entries({Python:s.python,JSON:s.json,CSV:s.csv,"함수":s.functions,"호출":s.calls})
    .map(([k,v])=>node("span",`${k} ${v.toLocaleString()}`)));
  $("scanInfo").textContent=data.busy?`학습 중 · ${data.progress}개 파일 확인 · 질문은 저장된 자료를 참고합니다`:data.error||
    (s.updated?`${new Date(s.updated).toLocaleString("ko-KR")} 갱신 · 재사용 ${s.reused} · 크기 초과 ${s.large} · 옵션 제외 ${s.disabled} · 오류 ${s.errors}`:"아직 색인이 없습니다. 아래에서 학습을 시작하세요.");
  if(data.knowledge?.auto) $("scanInfo").textContent += " · "+data.knowledge.auto;
  if(data.knowledge?.documents!==undefined) $("scanInfo").textContent += " · 문서 "+data.knowledge.documents+"건 · 원본 학습 (FAQ 보류)";
  if(data.knowledge?.stage) $("scanInfo").textContent += " · "+data.knowledge.stage+(data.knowledge.faq!==undefined?" · FAQ "+data.knowledge.faq+"건":"")+(data.knowledge.ocr?" · OCR "+Object.entries(data.knowledge.ocr).map(([k,v])=>k+" "+v).join(", "):"");
  if(!initialized){
    if(sessionStorage.getItem("pynote-local")===null && data.local_model) $("localModel").checked=true;
    localNote();
    $("json").checked=s.include_json;
    $("csv").checked=s.include_csv;
    $("limit").value=s.max_bytes/1000;
    initialized=true;
    loadInterpreters();
  }
  for(const id of ["json","csv","limit","start","forget"]) $(id).disabled=data.busy;
  const projects=s.projects||[];
  const styleLabel={api:"requests API",html:"HTML 파싱",selenium:"das_common 셀레늄"};
  $("projects").replaceChildren(...(projects.length?projects:[{name:"학습하기를 누르면 프로젝트 구조가 표시됩니다.",role:""}]).slice(0,40).map(item=>node("li",item.role?`${item.name} · ${item.role}${item.style?" · "+(styleLabel[item.style]||item.style):""}${(item.periods||[]).length?" · 기간 "+item.periods.length+"건":""}${item.pair?" · 비교 "+item.pair:""}`:item.name)));
  $("start").textContent=data.busy?"분석 중…":s.updated?"다시 학습":"학습하기";
  statusTimer=setTimeout(refresh,data.busy?800:5000);
}
$("scan").onsubmit=async e=>{
  e.preventDefault();
  await api("scan",{include_json:$("json").checked,include_csv:$("csv").checked,max_bytes:Number($("limit").value)*1000});
  notice("학습을 시작했습니다.");
  await refresh();
};
$("forget").onclick=async()=>{
  if(!confirm("학습 색인과 이 창의 대화·편집 내용을 지울까요? 원본은 유지되며 학습하기를 누를 때까지 자동 학습이 중지됩니다.")) return;
  await api("forget");
  location.reload();
};
function hitCard(hit){
  const py=hit.path.toLowerCase().endsWith(".py");
  const item=node(py?"button":"div","","result");
  item.append(node("small",`${hit.mode}  /  ${hit.path}${py?":"+hit.line:""}`),
    node("span",`${hit.kind} · ${hit.name}${hit.context?"  "+hit.context:""}`));
  if(py) item.onclick=async()=>{
    if(dirty&&!confirm("편집 중인 내용을 버리고 다른 파일을 열까요?")) return;
    const data=await api("open",{path:hit.path});
    view("editor");
    $("filename").textContent=hit.path;
    code.value=data.code;
    resetEdit();
    dirty=false;
    const offset=code.value.split("\n").slice(0,hit.line-1).join("\n").length+(hit.line>1?1:0);
    code.focus();
    code.setSelectionRange(offset,offset);
    code.scrollTop=Math.max(0,(hit.line-5)*23.8);
  };
  return item;
}
const replyBubbles=new WeakMap();
let sessions=[],session;
function redraw(){
  const talking=!!session.messages.length;
  $("chat").classList.toggle("talking",talking);
  $("assistantWelcome").hidden=talking;
  $("suggestions").hidden=true;
  $("messages").hidden=!talking;
  $("messages").replaceChildren();
  for(const msg of session.messages){
    if(replyBubbles.has(msg)){$("messages").append(replyBubbles.get(msg));continue;}
    const bubble=node("div","","bubble "+msg.role);
    replyBubbles.set(msg,bubble);
    bubble.append(chatAnswer(msg.text||"",msg.metrics?.finish_reason==="length",msg.role==="user"));
    appendReplyFiles(bubble,msg,true);
    for(const hit of msg.hits||[]) bubble.append(hitCard(hit));
    $("messages").append(bubble);
  }
  $("messages").scrollTop=$("messages").scrollHeight;
  $("history").replaceChildren();
  if(!sessions.length) $("history").append(node("small","아직 대화가 없습니다."));
  sessions.forEach(s=>{
    const b=node("button",s.messages[0].text);
    b.onclick=()=>{session=s;view("chat");redraw();};
    $("history").append(b);
  });
  document.querySelector(".send").disabled=!!session.pending;
  $("attachConfig").textContent=session.config?"설정 해제 ×":"+ 설정 JSON";
  $("attachConfig").disabled=!!session.pending;
  if(session.pending) $("messages").append(node("small","요청을 분석하고 있습니다…"));
}
$("attachConfig").onclick=()=>{
  if(session.config){session.config="";redraw();return;}
  if(confirm("이 대화의 코드 생성에만 사용할 JSON을 선택하세요. 인증정보는 먼저 제거하세요. 최대 64 KB입니다.")) $("configFile").click();
};
$("configFile").onchange=async e=>{
  const current=session,file=e.target.files[0];
  e.target.value="";
  if(!file) return;
  if(file.size>64000) return notice("64 KB 이하의 JSON을 선택하세요.");
  try{
    const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    JSON.parse(text);
    current.config=text;
    redraw();
    notice("설정을 첨부했습니다. 입수 또는 파싱 코드 작성을 요청하세요.");
  }catch{notice("UTF-8 JSON 파일을 확인하세요.");}
};
function newChat(){
  session={messages:[],focus:null,draft:null,config:""};
  $("question").value="";
  view("chat");
  redraw();
}
$("new").onclick=newChat;
async function ask(question){
  if(!question.trim()||session.pending) return;
  const current=session;
  if(!current.messages.length) sessions.unshift(current);
  current.pending=true;
  current.messages.push({role:"user",text:question});
  $("question").value="";
  redraw();
  try{
    const answer=await api("ask",{question,focus:current.focus,draft:current.draft,config:current.config,
      local_model:$("localModel").checked});
    if(answer.draft) current.draft=answer.draft;
    current.messages.push({...answer,role:"bot"});
    current.focus=answer.focus;
  }catch(error){current.messages.push({role:"bot",text:error.message});}
  finally{current.pending=false;redraw();}
}
$("ask").onsubmit=e=>{e.preventDefault();ask($("question").value);};
$("question").onkeydown=e=>{
  if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();$("ask").requestSubmit();}
};
document.querySelectorAll("[data-ask]").forEach(b=>b.onclick=()=>ask(b.dataset.ask));
async function search(){
  $("results").textContent="검색 중…";
  try{
    const {hits}=await api("search",{question:$("query").value,mode:$("mode").value});
    $("results").replaceChildren(node("p",hits.length?`${hits.length}건 표시 · 최대 100건`:"검색 결과가 없습니다. 학습 범위를 확인하세요."),...hits.map(hitCard));
  }catch(error){$("results").textContent=error.message;}
}
$("find").onsubmit=e=>{e.preventDefault();search();};
$("mode").onchange=search;
const code=$("code");
let dirty=false,revision=0,completionTimer,selected=0;
function resetEdit(){
  revision++;
  clearTimeout(completionTimer);
  $("choices").replaceChildren();
  $("proposal").hidden=$("confirm").hidden=true;
  $("report").textContent="";
}
$("review").onclick=async()=>{
  const version=revision;
  const result=await api("review",{code:code.value});
  if(version===revision) $("report").textContent=result.text;
};
$("edit").onsubmit=async e=>{
  e.preventDefault();
  resetEdit();
  const version=revision;
  const result=await api("edit",{question:$("instruction").value,code:code.value,focus:session.focus,
    line:code.value.slice(0,code.selectionStart).split("\n").length});
  if(version!==revision) return;
  $("report").textContent=result.text;
  $("proposal").value=result.code;
  $("proposal").hidden=$("confirm").hidden=false;
};
$("reject").onclick=resetEdit;
$("accept").onclick=()=>{code.value=$("proposal").value;dirty=true;resetEdit();notice("편집기에 적용했습니다. 서버 원본은 그대로입니다.");};
let planHistory=[], future=[], planVersion=0;
async function updatePlan(next, redo=[], importing=false){
  const version=++planVersion;
  const draft=$("steps").value;
  if(next.length){
    const plan=await api("plan",{history:next});
    if(version!==planVersion) return;
    if(importing && (planHistory.length||future.length||draft) && !confirm("현재 계획과 수정 이력을 불러온 계획으로 바꿀까요?")) return;
    $("tasks").replaceChildren(...plan.steps.map((s,i)=>node("li",s,i===plan.selected?"active":"")));
    $("summary").textContent=`${plan.steps.length}단계 · 대기 ${plan.timeout}초 · ${plan.retry}회 시도 · 문법 확인 완료`;
    $("commonLink").hidden=!plan.common;
    $("planHelp").textContent=plan.common?"실행 파일과 das_common.py를 같은 폴더에 두세요. Chrome, selenium, pandas, Pillow, webdriver-manager, tqdm, psutil이 필요합니다.":"독립 Chrome Selenium · 공통 파일이 필요 없습니다.";
    $("script").textContent=plan.code;
    $("steps").placeholder="예: 1단계 값을 'test@example.com'으로 변경 · 대기 15초 · #title 캡처 추가";
  }else{
    $("script").textContent="";
    $("tasks").replaceChildren();
    $("steps").placeholder="예: #show 클릭 → #title '조회 완료' 검증";
  }
  planHistory=next;
  future=redo;
  $("redo").disabled=!future.length;
  $("newPlan").disabled=!next.length&&!future.length;
  $("savePlan").disabled=$("back").disabled=$("planned").hidden=!next.length;
  if(draft===$("steps").value) $("steps").value="";
}
$("planner").onsubmit=e=>{
  e.preventDefault();
  updatePlan([...planHistory,$("steps").value]);
};
$("sample").onclick=()=>$("steps").value="#email 'info@example.com' 입력 → #email 검증 → #show 클릭 → #title '조회 완료' 검증";
$("back").onclick=()=>updatePlan(planHistory.slice(0,-1),[planHistory.at(-1),...future]);
$("redo").onclick=()=>updatePlan([...planHistory,future[0]],future.slice(1));
$("newPlan").onclick=()=>{
  if(confirm("현재 계획과 수정 이력을 지울까요?")) updatePlan([]);
};
$("savePlan").onclick=()=>downloadFile("pynote-plan.json",
  JSON.stringify({format:"pynote-plan",version:1,history:planHistory},null,2),"application/json");
$("loadPlan").onclick=()=>$("planFile").click();
$("planFile").onchange=async e=>{
  const file=e.target.files[0];
  e.target.value="";
  if(!file) return;
  if(file.size>256*1024) return notice("계획 파일은 256 KB 이하만 지원합니다.");
  let data;
  try{
    data=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer()));
  }catch{
    return notice("UTF-8 JSON 파일을 확인하세요.");
  }
  if(data?.format!=="pynote-plan"||data.version!==1||!Array.isArray(data.history)
    ||!data.history.length||data.history.length>50
    ||data.history.some(q=>typeof q!=="string"||!q.trim())){
    return notice("올바른 PyNote 계획 파일이 아닙니다.");
  }
  await updatePlan(data.history,[],true);
};
$("toEditor").onclick=()=>{
  if(dirty&&!confirm("저장하지 않은 편집 내용을 바꿀까요?")) return;
  code.value=$("script").textContent;
  $("filename").textContent="check_page.py";
  resetEdit();
  dirty=false;
  view("editor");
};
function downloadFile(name,text,type){
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([text],{type}));
  link.download=name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}
$("download").onclick=()=>{
  downloadFile($("filename").textContent.split("/").pop(),code.value,"text/plain;charset=utf-8");
  dirty=false;
};
async function complete(force=false){
  const pos=code.selectionStart,version=revision;
  const prefix=code.value.slice(0,pos).match(/[\w.]+$/)?.[0]||"";
  if(!force&&prefix.length<2) return;
  const {choices}=await api("complete",{code:code.value,prefix});
  if(version!==revision||pos!==code.selectionStart) return;
  selected=0;
  $("choices").replaceChildren(...choices.map((item,i)=>{
    const b=node("button",`${item.text}  ·  ${item.reference}`,i?"":"selected");
    b.onclick=()=>{
      code.setRangeText(item.text,pos-prefix.split(".").pop().length,pos,"end");
      dirty=true;
      resetEdit();
      code.focus();
    };
    return b;
  }));
}
code.oninput=()=>{clearTimeout(completionTimer);dirty=true;resetEdit();completionTimer=setTimeout(()=>complete(),220);};
code.onclick=()=>$("choices").replaceChildren();
code.onkeydown=e=>{
  const buttons=$("choices").children;
  if(e.ctrlKey&&e.code==="Space"){e.preventDefault();complete(true);return;}
  if(!buttons.length||e.isComposing) return;
  if(e.key==="Escape") $("choices").replaceChildren();
  else if(["ArrowDown","ArrowUp"].includes(e.key)){
    e.preventDefault();
    buttons[selected].classList.remove("selected");
    selected=(selected+(e.key==="ArrowDown"?1:-1)+buttons.length)%buttons.length;
    buttons[selected].classList.add("selected");
    buttons[selected].scrollIntoView({block:"nearest"});
  }else if(e.key==="Tab"||e.key==="Enter"){e.preventDefault();buttons[selected].click();}
  else if(!e.ctrlKey) $("choices").replaceChildren();
};
window.onbeforeunload=e=>{if(dirty||editorDirty||[...tabStates.values()].some(t=>t.dirty)){e.preventDefault();e.returnValue=true;}};
function localNote(){
  $("privacyText").textContent=$("localModel").checked
    ?"로컬 AI 자동 분담을 켠 질문만 이 컴퓨터의 127.0.0.1로 보내며 외부 AI로는 보내지 않습니다."
    :"외부 AI와 인터넷 검색 없이 서버 내부에서 처리합니다.";
}
$("localModel").checked=sessionStorage.getItem("pynote-local")==="1";
$("localModel").onchange=()=>{sessionStorage.setItem("pynote-local",$("localModel").checked?"1":"");localNote();};
localNote();
let moduleRows=[];
function listModules(){
  const q=$("moduleQuery").value.toLowerCase().trim();
  $("moduleHits").textContent=moduleRows.filter(row=>[row.id,row.category,row.summary,row.symbol].join(" ").toLowerCase().includes(q))
    .map(row=>row.id+" · "+row.summary+"\n"+row.symbol+row.signature).join("\n\n")||"일치하는 모듈이 없습니다.";
}
$("library").ontoggle=async()=>{
  if(!$("library").open)return;
  moduleRows=(await api("engine-library")).items;
  listModules();
};
$("moduleQuery").oninput=listModules;
async function phiStatus(){
  const state=await api("engine-phi-status");
  const gib=n=>n?(n/1073741824).toFixed(2)+" GiB":"미측정";
  $("qStatus").textContent=[state.stage|| (state.active?"작업 중":state.ollama?"Ollama · phi4-mini (별도 서비스)":state.loaded?state.current+" 준비 완료":state.available.length?"대기":"가중치 없음"),"사용 후보 "+(state.available.join(", ")||"없음"),
    "앱과 하위 프로세스 "+gib(state.ram.rss),"여유 "+gib(state.ram.available),"모델 사용 중 최대 "+gib(state.peak),
    state.fts?"FTS5":"일반 검색"].join(" · ");
}
setInterval(()=>{if(!$("legacy").hidden&&!$("studio").hidden)phiStatus();},5000);
let studioProposal=null;
let modelProfiles=[];
function modelLine(row){
  const name=row.model_id||"규칙 엔진";
  if(row.status==="미측정") return `${name}: 미측정 · ${row.note}`;
  const rss=row.max_rss_bytes?` · RSS ${row.max_rss_bytes}`:"";
  return `${name} (${row.backend}): 한글 ${row.korean_rate} · 문법 ${row.syntax_rate} · 업무 ${row.task_rate} · 수정 ${row.edit_rate} · 보존 ${row.preserve_rate}${rss}`;
}
async function engineStatus(){
  await phiStatus();
  const data=await api("engine-status");
  const board=data.models||{profiles:[],backend:"rule",resident:null};
  $("engineState").textContent=`등록 ${data.implemented.length}개 · 준비 중 ${data.pending.length}개`;
  if(!modelProfiles.length && board.profiles){
    modelProfiles=board.profiles;
    $("modelProfile").replaceChildren(...board.profiles.map(item=>{
      const option=document.createElement("option");
      option.value=item.id;
      option.textContent=`${item.name} · thinking ${item.thinking?"전환 가능":"없음"} · 기본 ${item.thinking_default?"켬":"끔"}`;
      return option;
    }));
    const current=board.profiles.find(item=>item.id==="phi4-mini")||board.profiles[0];
    $("modelProfile").value=current.id;
    $("modelThink").checked=current.thinking_default;
    $("modelContext").value=current.context;
  }
  $("modelNote").textContent=board.resident?`사용 중 ${board.resident.id} · ${board.resident.state}`:"가중치를 올리지 않으면 규칙 엔진을 사용합니다.";
  if($("modelBox").parentElement.open)showWeights().catch(()=>{});
}
$("modelBox").parentElement.ontoggle=()=>{
  if($("modelBox").parentElement.open)showWeights().catch(()=>{});
};
$("modelProfile").onchange=()=>{
  const item=modelProfiles.find(profile=>profile.id===$("modelProfile").value);
  const gemma=$("modelProfile").value.startsWith("gemma4-");
  $("modelContext").disabled=item?.id==="gemma4-12b";
  $("modelThreads").disabled=gemma;
  $("modelThink").disabled=gemma;
  $("modelLoad").textContent=gemma?"다음 채팅에 선택":"불러오기";
  if(gemma){
    $("modelThreads").value=1;
    $("modelNote").textContent="GGUF 등록 후 채팅에서 속도 검사 · CPU 1스레드 · 생각 모드 끔 · 컨텍스트 2048~4096 (12B는 2048 고정)";
  }
  if(!item) return;
  $("modelThink").checked=item.thinking_default;
  $("modelContext").value=item.context;
};
$("modelRegister").onclick=async()=>{
  const result=await api("engine-register",{profile:$("modelProfile").value,path:$("modelPath").value,threads:Number($("modelThreads").value),context:Number($("modelContext").value),thinking:$("modelThink").checked});
  $("modelTable").textContent=`등록 ${result.id} · 아키텍처 ${result.architecture_match?"일치":"불일치"}\n${result.compatibility.reasons.join(" ")}\nthinking ${result.compatibility.thinking}\n${result.preview}`;
};
$("modelLoad").onclick=async()=>{
  if($("modelProfile").value.startsWith("gemma4-")){
    $("manualModel").value=$("modelProfile").value;
    $("modelNote").textContent="다음 채팅 1회에 선택했습니다. 채팅에서 속도 검사를 실행할 수 있습니다.";
    return;
  }
  const result=await api("engine-load",{id:$("modelProfile").value});
  $("modelNote").textContent=result.loaded?`${result.id}를 올렸습니다.`:`규칙 엔진 · ${result.reason||""}`;
};
$("modelUnload").onclick=async()=>{
  $("manualModel").value="";
  await api("engine-unload",{});
  $("modelNote").textContent="모델을 내렸습니다.";
};
$("modelCompare").onclick=async()=>{
  const result=await api("engine-compare",{});
  const mock=(result.router&&result.router.mock||[]).map(row=>`모의 ${row.model||"규칙"} ${row.task} 문법 ${row.syntax_ok} 업무 ${row.task_ok}`);
  const real=(result.router&&result.router.llama||[]);
  $("modelTable").textContent=[...result.runs.map(modelLine), ...mock, real.length?real.join("\n"):"실제 llama.cpp 측정 없음"].join("\n");
};
async function showWeights(){
  const data=await api("engine-catalog");
  const resource=await api("engine-resources");
  const memory=resource.available==null?"메모리 측정 불가":`여유 ${Math.round(resource.available/1024/1024)}MiB`;
  const rss=resource.rss==null?"RSS 측정 불가":`앱 RSS ${Math.round(resource.rss/1024/1024)}MiB`;
  const cpu=resource.cpu==null?"CPU 측정 불가":`CPU ${resource.cpu}%`;
  $("routeResource").textContent=`${resource.progress} · 올라온 모델 ${resource.loaded||"없음"} · ${cpu} · ${memory} · ${rss} · 성공 사례는 업무 코드에서 검색하세요.`;
  $("sitePaths").textContent=`모델 폴더 ${data.model_dir} · 웹 페이지 ${data.web_dir||"이 서버"} · 경량 ${data.light} · 호출 ${API||""}/api/`;
  if(!$("routeModel").options.length){
    $("routeModel").replaceChildren(...data.models.map(item=>{
      const option=document.createElement("option");
      option.value=item.preflight.id;
      option.textContent=item.preflight.id;
      return option;
    }));
  }
  $("weightList").textContent=data.models.map(item=>{
    const info=item.preflight;
    return `${info.id} · ${item.install.state} ${item.install.received||0}/${item.install.total} · ${info.license} · ${info.official?"공식 GGUF":"변환 GGUF"} · ${info.license_note}`;
  }).join("\n");
  if(data.models.some(item=>item.install.state==="받는 중")) setTimeout(showWeights, 1000);
}
$("routePick").onclick=async()=>{
  const result=await api("engine-route",{question:$("studioAsk").value||"상품번호 기준 중복을 제거하고 가격 1만원 이상인 상품을 가격 내림차순으로 정렬",code:$("studioCode").value,mode:$("routeMode").value,manual:$("routeModel").value,keep:true});
  $("routeReason").textContent=`${result.choice} · ${result.reasons.join(" ")}`;
};
$("routeRelease").onclick=async()=>{await api("engine-release"); await showWeights();};
for(const id of ["weightLight","weightAll","weightOne"])$(id).onclick=()=>window.open(webPrefix+"/model-download.html","_blank","noopener,noreferrer");
$("weightStop").onclick=async()=>{await api("engine-download-cancel",{id:$("routeModel").value}); showWeights();};
$("weightDelete").onclick=async()=>{
  if(!confirm("선택한 모델 파일을 삭제할까요? 다시 설치하려면 수동 다운로드가 필요합니다."))return;
  await api("engine-model-delete",{id:$("routeModel").value});
  showWeights();
};
let fileSource=null, originalId=null, studioRevision=0;
const sourceText=()=>fileSource??$("studioCode").value;
const pySave=(name,text)=>downloadFile(name,text,"text/plain;charset=utf-8");
for(const stop of [true,false]){
  $(stop?"qStop":"qStart").onclick=async()=>{
    $("qStatus").textContent=stop?"중지 중":"준비 중";
    try{
      $("qStatus").textContent=(await api("engine-phi",{stop})).status;
    }catch(err){$("qStatus").textContent=err.message;}
  };
}
function showStudioTask(editing){
  $("studioPlan").hidden=editing;
  $("studioPatch").hidden=!editing;
  for(const [id,active] of [["studioNew",!editing],["studioEdit",editing]]){
    $(id).classList.toggle("solid", active);
    $(id).setAttribute("aria-pressed", String(active));
  }
  $(editing?"studioCode":"sampleBody").focus();
}
$("studioNew").onclick=()=>showStudioTask(false);
$("studioEdit").onclick=()=>showStudioTask(true);
$("studioPlan").oninput=()=>{
  studioRevision++;
  $("collectSave").disabled=true;
  $("previewStats").textContent=$("studioOut").textContent="";
  $("studioCodePreview").replaceChildren();
};
$("monthReset").onclick=()=>{
  $("monthKey").value=$("monthFrom").value=$("monthTo").value="";
  $("studioPlan").oninput();
};
$("studioDemo").onclick=()=>{
  $("req").closest("details").open=true;
  $("monthReset").click();
  $("studioPlan").oninput();
  $("req").value="https://example.org/products?page=1";
  $("sampleBody").value=JSON.stringify({items:[{id:1,price:12000},{id:2,price:8000},{id:3,price:16000}]});
  $("dataPath").value=$("dataCols").value="";
  $("studioAsk").value="가격 1만원 이상 내림차순 정렬";
};
$("studioPlan").onsubmit=async e=>{
  e.preventDefault();
  const seq=++studioRevision, question=$("studioAsk").value;
  const request=$("req").value.trim(), sample=$("sampleBody").value.trim();
  const path=$("dataPath").value.trim(), columns=$("dataCols").value.trim();
  const monthKey=$("monthKey").value, monthFrom=$("monthFrom").value, monthTo=$("monthTo").value;
  if(!sample){$("sampleBody").focus();return notice("JSON 또는 HTML 응답을 붙여 넣으세요.");}
  if(!request&&(question.trim()||monthKey||monthFrom||monthTo)){
    $("req").closest("details").open=true;
    $("req").focus();
    return notice("API 처리 조건이나 월별 수집을 사용하려면 API 주소를 입력하세요.");
  }
  if(request && sample.startsWith("<") && !path){
    $("dataPath").closest("details").open=true;
    $("dataPath").focus();
    return notice("API 응답이 HTML이면 반복 요소의 CSS 선택자를 입력하세요.");
  }
  const result=request
    ?await api("engine-source",{question,month_key:monthKey,month_from:monthFrom,month_to:monthTo,request,sample,path,columns})
    :await api(sample.startsWith("<")?"nocode-html":"nocode-json",{
      [sample.startsWith("<")?"html":"text"]:sample,selector:path,
      columns:columns?columns.split(",").map(column=>column.trim()).filter(Boolean):null
    });
  if(seq!==studioRevision)return;
  $("previewStats").textContent=request
    ?"생성 코드의 처리 조건과 정적 검사\n"+JSON.stringify([result.plan,result.stats],null,2)
    :"응답 표본용 파싱 코드 · PyCharm에서 실제 응답으로 확인하세요.";
  $("studioOut").textContent=result.code;
  $("studioCodePreview").replaceChildren(codeAnswerPanel(result.code,"python"));
  $("collectSave").textContent=request?"collect.py 저장":"parse_response.py 저장";
  $("collectSave").disabled=!!result.partial_sample;
  if(!result.partial_sample){$("caseName").value=question||"응답 표본 파싱";$("caseText").value=result.code;}
};
$("collectSave").onclick=()=>pySave($("req").value.trim()?"collect.py":"parse_response.py",$("studioOut").textContent);
function invalidateEdit(){
  studioRevision++;
  $("studioSave").disabled=true;
  $("studioDiff").textContent="";
}
$("studioCode").oninput=()=>{
  fileSource=null;
  $("studioSymbol").replaceChildren();
  invalidateEdit();
};
$("changeTask").oninput=$("studioSymbol").onchange=invalidateEdit;
$("pyInput").onchange=async e=>{
  const file=e.target.files[0];
  if(!file)return;
  if(file.size>2000000)return notice("2 MB 이하만 지원합니다.");
  const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
  $("studioCode").oninput();
  fileSource=text;
  $("studioCode").value=text;
  $("studioScan").click();
};
$("studioScan").onclick=async()=>{
  invalidateEdit();
  const seq=studioRevision;
  const result=await api("engine-analyze",{code:sourceText()});
  if(seq!==studioRevision)return;
  const options=result.symbols.filter(item=>item.kind!=="class").map(item=>
    new Option(item.qualname+" ("+item.start+"–"+item.end+")",item.id));
  $("studioSymbol").replaceChildren(...(options.length===1?options:[new Option("수정할 함수 또는 문장 선택",""),...options]));
};
$("studioPatch").onsubmit=async e=>{
  e.preventDefault();
  invalidateEdit();
  if(!$("studioSymbol").options.length)await $("studioScan").onclick();
  if(!$("studioSymbol").value){
    $("studioSymbol").focus();
    return notice("수정할 함수 또는 문장을 선택하세요.");
  }
  const activeRevision=studioRevision;
  const result=await api("engine-edit",{...journalTags(),code:sourceText(),symbol:$("studioSymbol").value,question:$("changeTask").value});
  if(activeRevision!==studioRevision)return;
  studioProposal=result;
  $("studioDiff").textContent=[result.model,...result.checks,...result.sources,result.diff].join("\n");
  $("studioSave").disabled=false;
};
$("studioSave").onclick=async()=>{
  const saved=await api("engine-accept",{code:sourceText(),ticket:studioProposal.ticket});
  originalId=saved.original_id;
  $("studioSave").disabled=true;
  $("undoCopy").disabled=false;
  $("caseName").value=$("changeTask").value;
  $("caseText").value=saved.code.length<=8000?saved.code:"";
  pySave("수정사본.py",saved.code);
};
$("undoCopy").onclick=async()=>{
  const restored=await api("engine-restore",{version_id:originalId,current:studioProposal.code});
  pySave("수정전.py",restored.code);
};
for(const remove of [true,false]){
  $(remove?"removeCase":"remember").onclick=async()=>{
    await api("engine-feedback",{question:$("caseName").value,code:$("caseText").value,remove});
    $("caseResults").textContent=remove?"삭제 완료":"등록 완료";
  };
}
$("related").onclick=async()=>{
  const {hits}=await api("engine-search",{question:$("caseName").value});
  $("caseResults").textContent=hits.map(h=>h.origin+"\n"+h.excerpt).join("\n\n")||"검색 결과 없음";
};
let agentDraft=null;
let diskRevision=null;
let agentMessages=[], openPath="", diskText="", editorDirty=false, fileClipped=false, fileEditable=false, mentions=[], fileIndex=null;
let syntaxComposing=false;
function editorLanguage(path){
  const ext=path.toLowerCase().split(".").pop();
  return ({py:"Python",pyw:"Python",pyi:"Python",json:"JSON",ipynb:"JSON",js:"JavaScript",ts:"JavaScript",jsx:"JavaScript",tsx:"JavaScript",sql:"SQL",html:"HTML",htm:"HTML",xml:"HTML",css:"CSS",csv:"CSV",tsv:"TSV"})[ext]||"일반 텍스트";
}
// Rainbow CSV: preserve every character and track logical records, not physical lines.
function csvColumnTokens(text, delimiter){
  const tokens=[];
  let column=0,start=0,quoted=false,fieldStart=true;
  const emit=(end,kind)=>{if(end>start)tokens.push({text:text.slice(start,end),kind});start=end;};
  const color=()=> "csv-"+(column%10);
  for(let i=0;i<text.length;i++){
    const ch=text[i];
    if(quoted){
      if(ch==='"'){
        if(text[i+1]==='"'){i++;continue;}
        quoted=false;
      }
      continue;
    }
    if(ch==='"'&&fieldStart){quoted=true;fieldStart=false;continue;}
    if(ch===delimiter){
      emit(i,color());emit(i+1,"csv-separator");column++;fieldStart=true;continue;
    }
    if(ch==="\r"||ch==="\n"){
      emit(i,color());
      if(ch==="\r"&&text[i+1]==="\n")i++;
      emit(i+1,"");column=0;fieldStart=true;continue;
    }
    if(ch==="\ufeff"&&i===0)continue;
    fieldStart=false;
  }
  emit(text.length,color());
  return tokens;
}
function csvDelimiter(text,language){
  if(language==="TSV")return "\t";
  // Infer common CSV dialects from consistent field counts in complete records.
  // Ignore separators inside quoted values; fall back to comma if ambiguous.
  const candidates=[",",";","\t","|"];
  let best=",",score=0;
  for(const delimiter of candidates){
    const counts=[];let quoted=false,fields=1,atStart=true,hasData=false;
    for(let i=0;i<text.length&&i<65536&&counts.length<20;i++){
      const ch=text[i];
      if(quoted){
        if(ch==='"'){if(text[i+1]==='"')i++;else quoted=false;}
        continue;
      }
      if(ch==='"'&&atStart){quoted=true;atStart=false;hasData=true;continue;}
      if(ch===delimiter){fields++;atStart=true;hasData=true;continue;}
      if(ch==="\r"||ch==="\n"){
        if(ch==="\r"&&text[i+1]==="\n")i++;
        if(hasData)counts.push(fields);
        fields=1;atStart=true;hasData=false;continue;
      }
      if(ch==="\ufeff"&&i===0)continue;
      atStart=false;hasData=true;
    }
    if(!quoted&&hasData&&text.length<=65536&&counts.length<20)counts.push(fields);
    if(!counts.length)continue;
    const modes=new Map();
    for(const n of counts)if(n>1)modes.set(n,(modes.get(n)||0)+1);
    for(const [n,freq] of modes){
      if(freq!==counts.length)continue;
      const rank=freq*100+Math.min(n,99);
      if(rank>score){score=rank;best=delimiter;}
    }
  }
  return best;
}
function syntaxTokens(text, language){
  if(language==="CSV"||language==="TSV")return csvColumnTokens(text,csvDelimiter(text,language));
  const id=String.raw`[\p{ID_Start}_$][\p{ID_Continue}$]*`;
  const number=String.raw`(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?[\d_]+)?[jJn]?)`;
  const quoted=String.raw`"(?:\\[^\n]|[^"\\\n])*(?:"|(?=\n)|$)|'(?:\\[^\n]|[^'\\\n])*(?:'|(?=\n)|$)`;
  const pyString=String.raw`(?:[rRbBuUfF]{1,2})?(?:'''(?:\\[\s\S]|(?!''')[\s\S])*(?:'''|$)|"""(?:\\[\s\S]|(?!""")[\s\S])*(?:"""|$)|`+quoted+")";
  const blockComment=String.raw`\/\*[\s\S]*?(?:\*\/|$)`;
  const rules={
    Python:[["comment",String.raw`#[^\n]*`],["string",pyString],["decorator",String.raw`@`+id+String.raw`(?:\.`+id+`)*`],["number",number],["word",id],["punct",String.raw`[+\-*\/%=!<>:&|^~()[\]{},.;]`]],
    JavaScript:[["comment",String.raw`//[^\n]*|`+blockComment],["string",quoted+"|"+String.raw`\x60(?:\\[\s\S]|[^\x60\\])*(?:\x60|$)`],["number",number],["word",id],["punct",String.raw`[+\-*\/%=!<>:&|^~()[\]{},.;?]`]],
    JSON:[["string",String.raw`"(?:\\[^\n]|[^"\\\n])*(?:"|(?=\n)|$)`],["number",String.raw`-?`+number],["word",id],["punct",String.raw`[{}\[\],:]`]],
    SQL:[["comment",String.raw`--[^\n]*|`+blockComment],["string",String.raw`'(?:''|[^'])*(?:'|$)|"(?:""|[^"])*(?:"|$)`],["number",number],["word",id],["punct",String.raw`[+\-*\/%=!<>:()[\],.;]`]],
    HTML:[["comment",String.raw`<!--[\s\S]*?(?:-->|$)`],["tag",String.raw`<\/?[A-Za-z][\w:-]*|<!DOCTYPE\b|\/?>`],["string",quoted],["word",id],["punct","="]],
    CSS:[["comment",blockComment],["string",quoted],["number",String.raw`#[0-9a-fA-F]{3,8}\b|`+number],["word",String.raw`[-A-Za-z_][\w-]*`],["punct",String.raw`[{}:;,.#()%]`]],
    CSV:[["string",String.raw`"(?:[^"]|"")*(?:"|$)`],["punct",","],["number",String.raw`(?:^|(?<=,))-?\d+(?:\.\d+)?(?=,|$|\n)`]],
    TSV:[["string",String.raw`"(?:[^"]|"")*(?:"|$)`],["punct",String.raw`\t`]]
  };
  if(!rules[language])return [{text,kind:""}];
  const keywordLists={
    Python:"and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield",
    JavaScript:"as async await break case catch class const continue debugger default delete do else export extends finally for from function if import in instanceof let new of return static super switch throw try typeof var void while with yield interface type implements public private protected",
    SQL:"select from where join inner outer left right full cross on group by order having as distinct union all insert into values update set delete create table alter drop limit offset with recursive case when then else end and or not in is exists between like asc desc over partition",
    JSON:""
  };
  const keywords=new Set((keywordLists[language]||"").split(" "));
  const builtins=new Set("abs all any bool bytes dict enumerate filter float int len list map max min next object open print range repr reversed round set sorted str sum super tuple type zip isinstance getattr setattr Exception ValueError TypeError KeyError RuntimeError".split(" "));
  const constants=new Set((language==="Python"?"True False None":language==="SQL"?"true false null":"true false null undefined NaN Infinity").split(" "));
  const re=new RegExp(rules[language].map(([kind,pattern])=>`(?<${kind}>${pattern})`).join("|"),"gu");
  const tokens=[];let offset=0,decl="";
  for(const m of text.matchAll(re)){
    if(m.index>offset)tokens.push({text:text.slice(offset,m.index),kind:""});
    let kind=Object.keys(m.groups).find(key=>m.groups[key]!==undefined);
    const value=m[0], next=text.slice(m.index+value.length,m.index+value.length+80), before=text.slice(Math.max(0,m.index-2),m.index);
    if(kind==="word"){
      const word=language==="SQL"?value.toLowerCase():value;
      if(decl){kind=decl;decl="";}
      else if(keywords.has(word)){
        kind="keyword";
        if(word==="def"||word==="function")decl="function";
        else if(word==="class")decl="class";
      }else if(constants.has(word))kind="constant";
      else if(language==="Python"&&builtins.has(word))kind="builtin";
      else if((language==="Python"||language==="JavaScript"||language==="SQL")&&/^\s*\(/.test(next))kind="function";
      else if(before.endsWith("."))kind="attribute";
      else if(language==="HTML"&&/^\s*=/.test(next))kind="attribute";
      else if(language==="CSS"&&/^\s*:/.test(next))kind="attribute";
      else if(language==="Python"&&(word==="self"||word==="cls"))kind="attribute";
      else kind="";
    }else{
      if(kind==="string"&&language==="JSON"&&/^\s*:/.test(next))kind="attribute";
      if(kind!=="comment")decl="";
    }
    tokens.push({text:value,kind});
    offset=m.index+value.length;
  }
  if(offset<text.length)tokens.push({text:text.slice(offset),kind:""});
  return tokens;
}
function renderSyntax(text,language,target,errors=[]){
  if(text.length>160000)return false;
  let tokens=syntaxTokens(text,language);
  if(tokens.length>30000)return false;
  const marks=errors.filter(e=>Number.isInteger(e.start)&&Number.isInteger(e.end)&&e.start>=0&&e.end>e.start&&e.end<=text.length)
    .sort((a,b)=>a.start-b.start);
  const fragment=document.createDocumentFragment();
  let offset=0;
  function append(value,kind,error){
    if(!value)return;
    if(kind||error){
      const span=document.createElement("span");
      const mark=error?(error.severity==="warning"?"syntax-warn":"syntax-error"):"";
      span.className=[kind?"syntax-"+kind:"",mark].filter(Boolean).join(" ");
      span.textContent=value;
      if(error)span.title=error.message+" · "+error.detail;
      fragment.append(span);
    }else fragment.append(document.createTextNode(value));
  }
  for(const token of tokens){
    const end=offset+token.text.length;
    const boundaries=[offset,end];
    for(const mark of marks){
      if(mark.start>offset&&mark.start<end)boundaries.push(mark.start);
      if(mark.end>offset&&mark.end<end)boundaries.push(mark.end);
    }
    boundaries.sort((a,b)=>a-b);
    for(let i=1;i<boundaries.length;i++){
      const l=boundaries[i-1],h=boundaries[i];
      append(token.text.slice(l-offset,h-offset),token.kind,marks.find(e=>e.start<h&&e.end>l));
    }
    offset=end;
  }
  target.replaceChildren(fragment);
  return true;
}
// Baselines stay in this page's memory, not in browser storage or the chat journal.
const changeBaselines=new Map();
let editorDiagnostic=null, diagnosticTimer=null, diagnosticSerial=0, diagnosticBusy=false, diagnosticPending=null;
function rememberBaseline(path,text){
  if(!path)return;
  if(!changeBaselines.has(path)&&changeBaselines.size>=20)changeBaselines.delete(changeBaselines.keys().next().value);
  changeBaselines.set(path,text);
}
function changedLineMarks(diff){
  const marks=new Map();
  for(const hunk of parseDiff(diff)){
    const rows=hunk.rows;
    for(let i=0;i<rows.length;){
      if(rows[i].kind==="context"){i++;continue;}
      let j=i;
      while(j<rows.length&&rows[j].kind!=="context")j++;
      const group=rows.slice(i,j), removed=group.some(row=>row.kind==="del");
      const added=group.filter(row=>row.kind==="add");
      for(const row of added)marks.set(row.new,removed?"modified":"added");
      if(removed&&!added.length)marks.set(group[0].newAnchor||1,"deleted");
      i=j;
    }
  }
  return marks;
}
function editorChanges(text){
  return editorDiagnostic?.path===openPath&&editorDiagnostic.text===text?editorDiagnostic.marks||new Map():new Map();
}
function editorErrors(text){
  return editorDiagnostic?.path===openPath&&editorDiagnostic.text===text?editorDiagnostic.errors:[];
}
function paintGutter(text){
  const count=Math.max(1,text.split("\n").length);
  const errors=editorErrors(text);
  const bad=new Set(errors.filter(e=>e.severity!=="warning").map(e=>e.line));
  const warned=new Set(errors.filter(e=>e.severity==="warning").map(e=>e.line));
  const changes=editorChanges(text);
  if(!bad.size&&!warned.size&&!changes.size){$("linenos").textContent=Array.from({length:count},(_,i)=>i+1).join("\n");return;}
  const fragment=document.createDocumentFragment();
  let plain="";
  for(let i=1;i<=count;i++){
    if(i>1)plain+="\n";
    const change=changes.get(i)||(i===count&&changes.has(count+1)?"deleted":"");
    if(bad.has(i)||warned.has(i)||change){
      if(plain){fragment.append(document.createTextNode(plain));plain="";}
      const span=node("span",String(i),[bad.has(i)?"errorLine":"",warned.has(i)&&!bad.has(i)?"warnLine":"",change?"changedLine change-"+change:""].filter(Boolean).join(" "));
      span.title=[change==="added"?"추가된 행":change==="modified"?"수정된 행":change==="deleted"?"인접 삭제 위치":"",bad.has(i)?"확정 오류":warned.has(i)?"경고":""].filter(Boolean).join(" · ");
      fragment.append(span);
    }else plain+=String(i);
  }
  if(plain)fragment.append(document.createTextNode(plain));
  $("linenos").replaceChildren(fragment);
}
function diagnosticSummary(items, supported){
  const list=Array.isArray(items)?items:[];
  const errors=list.filter(item=>item.severity!=="warning");
  const warnings=list.filter(item=>item.severity==="warning");
  if(errors.length)return {text:"확정 오류 "+errors.length+"개 · "+errors[0].line+"행 · "+errors[0].message, item:errors[0], confirmed:true};
  if(warnings.length)return {text:"경고 "+warnings.length+"개 · "+warnings[0].line+"행 · "+warnings[0].message, item:warnings[0], confirmed:false};
  return {text:supported?"검사 통과 · 실행 미검증":"", item:null, confirmed:false};
}
function diagnosticStatus(label,error=null,confirmed=false){
  const status=$("editorDiagnostic");
  status.hidden=!label;
  status.textContent=label;
  status.classList.toggle("error",!!confirmed);
  status.classList.toggle("warn",!!error&&!confirmed);
  status.disabled=!error;
  status.title=error?error.message+" · "+error.detail:"로컬 문법 검사 · 실행하지 않음";
  $("codeview").setAttribute("aria-invalid",String(!!confirmed));
  const fix=editorDiagnostic?.path===openPath&&editorDiagnostic.text===editorText()?editorDiagnostic.fix:null;
  const button=$("fixImports");
  button.hidden=!fix||!fileEditable||fileClipped;
  button.textContent=fix?"import "+fix.imports.length+"개 추가":"import 추가";
  button.title=fix?fix.imports.join("\n"):"확인된 import 추가 · AI 호출 없음";
}
function scheduleSyntaxCheck(text){
  const language=editorLanguage(openPath);
  const supported=!!openPath&&!fileClipped&&fileEditable;
  const baseline=changeBaselines.get(openPath)??text;
  clearTimeout(diagnosticTimer);
  const serial=++diagnosticSerial;
  diagnosticPending=null;
  if(!supported||syntaxComposing){
    editorDiagnostic=null;
    diagnosticStatus("");
    return;
  }
  if(editorDiagnostic?.path===openPath&&editorDiagnostic.text===text&&editorDiagnostic.baseline===baseline){
    const summary=diagnosticSummary(editorDiagnostic.errors, editorDiagnostic.supported);
    diagnosticStatus(summary.text, summary.item, summary.confirmed);
    return;
  }
  editorDiagnostic=null;
  renderProblems();
  diagnosticStatus("문법 검사 대기");
  const job={serial,path:openPath,text,baseline};
  diagnosticTimer=setTimeout(()=>{
    if(serial!==diagnosticSerial)return;
    diagnosticPending=job;
    runSyntaxCheck();
  },450);
}
async function runSyntaxCheck(){
  if(diagnosticBusy||!diagnosticPending)return;
  const job=diagnosticPending;
  diagnosticPending=null;
  diagnosticBusy=true;
  try{
    const body={path:job.path,code:job.text,names:true,dependencies:/\.py$/i.test(job.path)};
    if(job.baseline!==job.text)body.baseline=job.baseline;
    const result=await api("syntax-check",body);
    if(job.serial!==diagnosticSerial||job.path!==openPath||job.text!==editorText()||syntaxComposing)return;
    const errors=Array.isArray(result.errors)?result.errors:[];
    editorDiagnostic={path:job.path,text:job.text,baseline:job.baseline,errors,fix:result.fix||null,supported:result.supported,diff:result.diff||"",interpreter:result.interpreter||"",environment:result.environment||null,dependencyNote:result.dependency_note||"",marks:changedLineMarks(result.diff||"")};
    renderProblems();
    paintGutter(job.text);
    paintEditor(job.text);
    const summary=diagnosticSummary(errors, result.supported);
    diagnosticStatus(summary.text, summary.item, summary.confirmed);
  }catch{
    if(job.serial===diagnosticSerial)diagnosticStatus("문법 검사 실패");
  }finally{
    diagnosticBusy=false;
    if(diagnosticPending)runSyntaxCheck();
  }
}
function syncCodeScroll(){
  const view=$("codeview"),paint=$("codePaint"),highlight=$("codeHighlight");
  $("linenos").scrollTop=view.scrollTop;
  paint.style.width=view.clientWidth+"px";
  paint.style.height=view.clientHeight+"px";
  highlight.style.transform=`translate(${-view.scrollLeft}px,${-view.scrollTop}px)`;
}
function updateEditorPosition(){
  const view=$("codeview");
  const prefix=view.value.slice(0,view.selectionEnd);
  const line=prefix.split("\n").length;
  $("editorPosition").textContent=`${line}행 : ${prefix.length-prefix.lastIndexOf("\n")}열`;
}
function paintEditor(text){
  const view=$("codeview"),paint=$("codePaint"),highlight=$("codeHighlight");
  const language=editorLanguage(openPath);
  let enabled=false;
  if(openPath&&text&&!syntaxComposing&&language!=="일반 텍스트"){
    try{enabled=renderSyntax(text,language,highlight,editorErrors(text));}catch{enabled=false;}
  }
  if(!enabled)highlight.replaceChildren();
  view.classList.toggle("syntax-on",enabled);
  paint.hidden=!enabled;
  $("editorLanguage").textContent=language+(enabled?(["CSV","TSV"].includes(language)?" · Rainbow CSV · 열 색상":" · 문법 강조"):openPath&&language!=="일반 텍스트"&&text&&!syntaxComposing?" · 일반 표시":"");
  syncCodeScroll();
  updateEditorPosition();
}
function lineNumbers(text){
  text=text||"";
  paintGutter(text);
  paintEditor(text);
  scheduleSyntaxCheck(text);
}
let tabs=[], navigationId=0, pinned=null, answeringPath="";
const tabStates=new Map();
function rememberTab(){
  if(!openPath)return;
  const v=$("codeview");
  tabStates.set(openPath,{start:v.selectionStart,end:v.selectionEnd,top:v.scrollTop,left:v.scrollLeft,
    revision:diskRevision,dirty:editorDirty,full:fileEditable&&!fileClipped,
    ...(editorDirty?{base:diskText,text:v.value}:{})});
}
function questionBar(){
  const path=answeringPath||pinned?.path;
  $("questionBar").hidden=!path;
  $("goSource").textContent=path?(answeringPath?"답변 중 · ":"질문 고정 · ")+path+
    (pinned?.path===path&&pinned.selection?" · "+pinned.selection.start+"–"+pinned.selection.end+"행":""):"";
  $("goSource").title=path?"질문 파일로 이동 · "+path:"";
  $("unpinSource").hidden=!pinned||!!answeringPath;
  $("sourceScope").disabled=!!pinned;
  $("chatMode").disabled=!!pinned;
  $("pinSource").disabled=!fileEditable||!!answeringPath;
  $("pinSource").textContent=pinned&&pinned.path===openPath?"다시 고정":"질문 고정";
}
function releasePin(){
  clearAutoRowPrefix();
  pinned=null;
  pendingSelection=null;
  $("sourceScope").value="none";
  questionBar();drawMentions();drawTabs();
}
function editorContext(){
  const view=$("codeview");
  return {path:openPath, text:view.value, cursor:view.selectionStart, selection:selectedLines(true),
    editable:fileEditable,clipped:fileClipped,revision:diskRevision,saved:diskText};
}
$("pinSource").onclick=()=>{
  if(!fileEditable)return;
  pinned=editorContext();
  $("chatMode").value="ai";
  pendingSelection=null;
  $("sourceScope").value=pinned.selection?"selection":/\.py$/i.test(pinned.path)?"indexed":"file";
  questionBar();drawMentions();drawTabs();
  $("prompt").focus();
};
$("unpinSource").onclick=releasePin;
$("goSource").onclick=()=>openFile(answeringPath||pinned?.path).catch(error=>notice(error.message));
$("quickOpen").onclick=()=>openPalette().catch(error=>notice(error.message));
$("startOpen").onclick=()=>$("quickOpen").click();
$("startFind").onclick=()=>$("searchAll").click();
$("toggleTree").onclick=()=>{
  const hidden=$("workspace").classList.toggle("treeClosed");
  $("toggleTree").setAttribute("aria-expanded",String(!hidden));
};

function markTab(){
  const name=openPath||"파일 없음";
  $("tabName").textContent=fileClipped?name+" · 앞부분만":openPath&&!fileEditable?name+" · 읽기 전용":editorDirty?name+" · 수정됨":name;
  $("openFull").hidden=!/\.py$/i.test(openPath)||fileEditable||(!fileClipped&&!diskRevision);
  $("saveFile").disabled=!openPath||!fileEditable||fileClipped||!editorDirty;
  $("welcome").hidden=true;
  $("tabName").title=name;
  questionBar();
  drawTabs();
}
function drawTabs(){
  const names=new Set(),duplicates=new Set();
  for(const path of tabs){
    const name=path.split("/").pop();
    if(names.has(name))duplicates.add(name);
    names.add(name);
  }
  $("tabs").replaceChildren(...tabs.map(path=>{
    const wrap=node("span","","tabitem");
    const button=node("button", path.split("/").pop(), path===openPath?"tabon":"");
    button.type="button";
    button.title=path;
    const changed=path===openPath?editorDirty:tabStates.get(path)?.dirty;
    wrap.classList.toggle("modified",!!changed);
    wrap.classList.toggle("asking",path===(answeringPath||pinned?.path));
    button.setAttribute("aria-current",String(path===openPath));
    if(duplicates.has(button.textContent))button.textContent=path;
    button.onclick=()=>openFile(path).catch(error=>notice(error.message));
    const close=node("button","×","tabx");
    close.type="button";
    close.title=path+" 탭 닫기";close.setAttribute("aria-label",close.title);
    close.onclick=event=>{ event.stopPropagation(); closeTab(path); };
    wrap.append(button, close);
    return wrap;
  }));
}
function touchTab(path){
  if(path&&!tabs.includes(path))tabs.push(path);
}
function closeTab(path){
  if((path===openPath?editorDirty:tabStates.get(path)?.dirty)&&!confirm(path+"의 미저장 수정을 버릴까요?"))return;
  const idx=tabs.indexOf(path);
  tabs=tabs.filter(item=>item!==path);
  tabStates.delete(path);
  if(pinned?.path===path)releasePin();
  if(path===openPath){
    ++navigationId;
    setEditor("","",false);
    const next=tabs[idx]||tabs[idx-1];
    if(next)openFile(next).catch(error=>notice(error.message));
  }
  drawTabs();
}
function setEditor(path, text, clipped, revision=null, editable=true){
  closeHints();
  diskRevision=revision;
  if(pinned?.path===path&&text!==pinned.text)releasePin();
  if(openPath!==(path||"")&&!pinned){
    $("sourceSyncStatus").textContent="";
    $("agencyTag").value="";
    $("folderTag").value="";
    pickJournal(null);
    clearAutoRowPrefix();
    pendingSelection=null;
    $("sourceScope").value="none";
    drawMentions();
  }
  openPath=path||"";
  selectFolder(openPath.split("/").slice(0,-1).join("/"));
  diskText=(text||"").replace(/\r\n?/g,"\n");
  if(openPath&&!changeBaselines.has(openPath)&&editable&&!clipped)rememberBaseline(openPath,diskText);
  editorDirty=false;
  fileClipped=!!clipped;
  fileEditable=!!openPath&&editable&&!fileClipped;
  $("codeview").value=diskText;
  $("codeview").readOnly=!fileEditable;
  $("codeview").scrollTop=0;
  $("codeview").scrollLeft=0;
  lineNumbers(diskText);
  $("editdiff").hidden=true;
  $("editdiff").replaceChildren();
  touchTab(openPath);
  markTab();
}
function editorText(){ return $("codeview").value; }
function parseDiff(text){
  const hunks=[];
  let hunk=null,oldLine=0,newLine=0,oldLeft=0,newLeft=0;
  for(const line of (text||"").split("\n")){
    const header=line.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/);
    if(header){
      oldLine=Number(header[1]);newLine=Number(header[3]);
      oldLeft=header[2]===undefined?1:Number(header[2]);
      newLeft=header[4]===undefined?1:Number(header[4]);
      if(oldLeft===0)oldLine++;
      if(newLeft===0)newLine++;
      hunk={oldStart:oldLine,newStart:newLine,rows:[]};hunks.push(hunk);
      continue;
    }
    if(!hunk||(!oldLeft&&!newLeft))continue;
    const kind=line[0];
    if(kind==="-"&&oldLeft>0){
      hunk.rows.push({kind:"del",old:oldLine++,new:null,newAnchor:Math.max(1,newLine),text:line.slice(1)});oldLeft--;
    }else if(kind==="+"&&newLeft>0){
      hunk.rows.push({kind:"add",old:null,new:newLine++,oldAnchor:Math.max(1,oldLine),text:line.slice(1)});newLeft--;
    }else if(kind===" "&&oldLeft>0&&newLeft>0){
      hunk.rows.push({kind:"context",old:oldLine++,new:newLine++,text:line.slice(1)});oldLeft--;newLeft--;
    }
  }
  return hunks;
}
function jumpDiffLine(line,target,expected){
  if(!target||openPath!==target)return notice("먼저 변경 대상 파일을 열어 주세요: "+(target||""));
  if(expected!==undefined&&editorText()!==expected)return notice("원본이 변경되었습니다. 현재 파일의 변경점을 다시 확인해 주세요.");
  const view=$("codeview"),lines=view.value.split("\n");
  line=Math.min(lines.length,Math.max(1,line));
  const start=lines.slice(0,line-1).reduce((n,v)=>n+v.length+1,0);
  view.focus();view.setSelectionRange(start,start);
  const height=parseFloat(getComputedStyle(view).lineHeight)||20;
  view.scrollTop=Math.max(0,(line-3)*height);
  syncCodeScroll();updateEditorPosition();
}
function diffNode(text,options={}){
  const panel=node("div","","diff numberedDiff");
  const hunks=parseDiff(text);
  if(!hunks.length){panel.textContent=text||"변경점이 없습니다.";return panel;}
  const head=node("div","","diffRow diffColumns");
  head.append(node("span","원본"),node("span","수정"),node("span",""),node("span","변경 코드"));
  panel.append(head);
  function jump(row){
    const after=!!options.after;
    jumpDiffLine(after?(row.new??row.newAnchor??1):(row.old??row.oldAnchor??1),options.target,options.expected);
  }
  for(const hunk of hunks){
    const added=hunk.rows.filter(row=>row.kind==="add");
    const removed=hunk.rows.filter(row=>row.kind==="del");
    const first=hunk.rows.find(row=>row.kind!=="context")||hunk.rows[0];
    const original=removed[0]?.old??added[0]?.oldAnchor??hunk.oldStart;
    const revised=added[0]?.new??removed[0]?.newAnchor??hunk.newStart;
    const description=(removed.length?"원본 "+original+"행부터":"원본 "+original+"행 위치에 추가")+
      " → 수정 "+revised+"행부터 · +"+added.length+" / −"+removed.length;
    const header=node(options.target?"button":"div",description,"diffHunk");
    if(options.target){header.type="button";header.title="편집기 해당 위치로 이동";header.onclick=()=>jump(first);}
    panel.append(header);
    for(const row of hunk.rows){
      const item=node("div","","diffRow "+row.kind);
      const old=node("span",row.old===null?"":String(row.old),"diffLine");
      const next=node("span",row.new===null?"":String(row.new),"diffLine");
      const sign=node("span",row.kind==="add"?"+":row.kind==="del"?"−":" ","diffSign");
      const code=node("span",row.text||" ","diffText");
      item.append(old,next,sign,code);
      if(options.target){item.title="클릭하여 해당 행으로 이동";item.onclick=()=>jump(row);}
      panel.append(item);
    }
  }
  return panel;
}
function drawMentions(){
  const chips=mentions.map(path=>{
    const chip=node("button", "@"+path, "chip");
    chip.type="button";
    chip.onclick=()=>{ mentions=mentions.filter(item=>item!==path); drawMentions(); };
    return chip;
  });
  if(pendingSelection&&!pinned){
    const chip=node("button", `${pendingSelection.start}–${pendingSelection.end}행`, "chip");
    chip.type="button";
    chip.onclick=()=>{ clearAutoRowPrefix(); pendingSelection=null; if($("sourceScope").value==="selection")$("sourceScope").value="none"; drawMentions(); };
    chips.push(chip);
  }
  $("mentions").replaceChildren(...chips);
  updateQuestionModes();
}
function addMention(path){
  if(!path||!path.endsWith(".py")||mentions.includes(path)||mentions.length>=3) return;
  mentions.push(path);
  drawMentions();
}
let journalId="";
function pickJournal(item){
  journalId=item?.id||"";
  $("journalPicked").hidden=!journalId;
  $("journalPicked").textContent=journalId?item.date+" 이어서 질문 · 해제 ×":"";
  if($("journalBox").open)$("journalBox").close();
  if(item)$("prompt").focus({preventScroll:true});
}
$("journalPicked").onclick=()=>pickJournal(null);
$("journalClose").onclick=()=>$("journalBox").close();
$("journalBox").onclose=()=>$("journalResults").replaceChildren();
function journalTags(){
  const agency=$("agencyTag").value.trim(), folder=$("folderTag").value.trim();
  return {...(agency?{agency}:{}),...(folder?{folder}:{})};
}
let historyOffset=0;
async function searchJournal(offset=0){
  historyOffset=offset;
  const data=await api("journal",{query:$("journalQuery").value,agency:$("agencyFilter").value.trim(),folder:$("folderFilter").value.trim(),status:$("statusFilter").value,offset});
  $("journalPrev").disabled=!offset;
  $("journalNext").disabled=data.items.length<12;
  $("journalFolder").textContent=data.folder+(data.fts?" · FTS5":" · 일반 검색");
  for(const key of ["agency","folder"]){
    $(key+"Choices").replaceChildren(...data.categories[key].map(value=>new Option(value,value)));
  }
  const list=$("journalResults");
  list.replaceChildren();
  if(!data.items.length)list.textContent="저장된 대화가 없습니다.";
  for(const item of data.items){
    const button=node("button",item.date+" · 이어서 질문");
    button.onclick=()=>pickJournal(item);
    const details=node("details","");
    details.append(node("summary","원문 · 분류 · PyCharm 처리 결과"));
    details.ontoggle=async()=>{
      if(!details.open||details.children.length>1)return;
      const row=await api("journal-detail",{id:item.id});
      const agency=node("input",""),folder=node("input",""),status=node("select",""),note=node("textarea","");
      agency.setAttribute("list","agencyChoices");
      folder.setAttribute("list","folderChoices");
      agency.value=row.agency;agency.placeholder="기관명";
      folder.value=row.folder;folder.placeholder="폴더";
      for(const name of ["미확인","성공","실패"])status.append(new Option(name,name));
      status.value=row.status;
      note.value=row.note;note.placeholder="실행 결과 또는 해결 방법 (민감정보 제외)";
      const save=node("button","분류 및 결과 저장");
      save.onclick=async()=>{
        await api("journal-update",{id:item.id,status:status.value,note:note.value,agency:agency.value,folder:folder.value});
        await searchJournal(historyOffset);
        notice("기록을 갱신했습니다.");
      };
      const fields=node("div","","historyFields");
      fields.append(agency,folder,status);
      details.append(fields,note,save,node("pre",[row.question,row.answer,row.error,row.code,row.files==="{}"?"":row.files,...row.outcomes.map(x=>x.stamp+" "+x.status+" "+x.note)].filter(Boolean).join("\n\n")));
    };
    list.append(button,node("div",item.agency+" / "+(item.folder||"기본")+" · "+item.focus),details,node("pre",item.excerpt));
  }
}
$("journalPrev").onclick=()=>searchJournal(Math.max(0,historyOffset-12));
$("journalNext").onclick=()=>searchJournal(historyOffset+12);
$("journalOpen").onclick=()=>{$("journalBox").showModal();searchJournal();};
$("journalForm").onsubmit=e=>{e.preventDefault();searchJournal();};
function formatChatProse(text){
  // Display only. Keep actual answers, inline code, URLs and code-like lines intact.
  return text.replace(/\r\n?/g,"\n").split("\n").map(line=>{
    if(!line.trim() || /^\s{2,}\S|^\t|^\s*(?:>>>|def |class |async def |from \S+ import |import |return |if .+:|for .+:|while .+:|try:|except\b|print\(|[A-Za-z_]\w*\s*=(?!=)|<[/!?]?\w)/.test(line))return line;
    const protectedParts=[];
    const masked=line.replace(/\x60+[^\x60]*\x60+|https?:\/\/[^\s]+|(?:[A-Za-z]:\\|\/)[^\s]+/g,value=>{
      const key="\uE000"+protectedParts.length+"\uE001";
      protectedParts.push(value);return key;
    });
    const headings={__proto__:null,"change mode":"변경 방식","mode":"방식","change":"변경 내용","changes":"변경 사항","summary":"요약","root cause":"근본 원인","suggested fix":"수정 제안","explanation":"설명","before":"수정 전","after":"수정 후","review":"검토","analysis":"분석","warning":"주의","solution":"해결 방법","reason":"이유","fix":"수정 방법","old":"기존 코드","new":"수정 코드","message":"설명","patch":"수정안","selection":"선택 영역","file":"파일","edit":"수정","replace":"교체","insert":"삽입","delete":"삭제"};
    let formatted=masked
      .replace(/^(\s*(?:#{1,6}\s+|[-*]\s+)?(?:\*\*)?)([a-z]+(?: [a-z]+)?)(?=(?:\*\*)?\s*(?:[:：]|$))/i,
        (_,prefix,key)=>prefix+(headings[key.toLowerCase()]||key))
      .replace(/^(.*(?:변경 방식|방식)\**\s*[:：]\s*\**)(selection|file|edit|replace|insert|delete|patch|review)\b/i,
        (_,prefix,key)=>prefix+headings[key.toLowerCase()])
      // Split short list items and headings as well as long prose.
      .replace(/[ \t]+(?=(?:#{1,6}[ \t]+|(?:\d{1,2}[.)]|[-*•])[ \t]+)(?:[가-힣A-Za-z\uE000]|\*\*))/g,"\n")
      .replace(/([가-힣](?:다|요|죠|까|시오|니다)[.!?。！？])(?:[ \t]+|(?=[가-힣]))(?=[가-힣A-Z\uE000])/g,"$1\n")
      .replace(/([!?。！？])[ \t]+(?=[가-힣A-Z])/g,"$1\n");
    return formatted.replace(/\uE000(\d+)\uE001/g,(_,i)=>protectedParts[Number(i)]);
  }).join("\n");
}
function formatChatPreview(text){
  // An opening fence may be incomplete while the model is generating.
  // Never run the prose formatter inside a code block.
  return text.split(/(\x60\x60\x60)/).map((part,i)=>i%4===0?formatChatProse(part):part).join("");
}
function appendReplyFiles(box,msg,editor=false){
    if(msg.metrics?.finish_reason==="length")return;
    function addEditor(part,path,source){
      if(editor&&path.endsWith(".py")){
        const open=node("button","편집기로 보내기");
        open.onclick=()=>{
          if(dirty&&!confirm("저장하지 않은 편집 내용을 바꿀까요?")) return;
          code.value=source;
          $("filename").textContent=path.split("/").pop();
          resetEdit();
          dirty=true;
          view("editor");
        };
        part.append(open);
      }
    }
    const extractor=msg.files?.["extract_html.py"];
    if(typeof extractor==="string"){
      const part=node("details","","htmlExtractor");
      part.open=true;
      part.append(node("summary","Python 추출 코드"),
        node("p","같은 폴더에 input.html을 두고 실행하거나 extract(response.text)를 호출하세요."),
        codeAnswerPanel(extractor,"python",{path:"extract_html.py",copy:"Python 코드 복사",save:"extract_html.py 저장"}));
      addEditor(part,"extract_html.py",extractor);
      box.append(part,node("strong","추출 결과"));
    }
    if(msg.example){
      box.append(codeAnswerPanel(msg.example,msg.language||"python",{
        copy:extractor?"결과 복사":"복사",save:"초안 저장",base:"draft"
      }));
    }
    if(msg.example && (msg.example.includes("das_common")||msg.example.includes("bot."))){
      const link=node("a","das_common.py 받기");
      link.href=webPrefix+"/das_common.py";
      link.download="das_common.py";
      box.append(link);
    }
    for(const [path,source] of Object.entries(msg.files||{})){
      if(path==="extract_html.py")continue;
      const part=node("details","");
      part.append(node("summary",path),codeAnswerPanel(source,path.split(".").pop(),{path:path.split("/").pop(),save:"파일 받기"}));
      part.open=path.endsWith(".json");
      addEditor(part,path,source);
      box.append(part);
    }
}
function codeAnswerPanel(source,language="python",actions={}){
  const code=String(source||"");
  // Use the shared display without interpreting code as HTML or markdown.
  return makeCodePanel(code,language,true,true,actions);
}
function inferAnswerLanguage(source,language=""){
  if(language.trim())return language.trim();
  const text=source.trim();
  if(/^(?:<!doctype|<\/?[a-z][\w:-]*(?:\s|>|\/))/i.test(text))return "html";
  if(/^[{\[]/.test(text)&&/["][^"\n]+["]\s*:/.test(text))return "json";
  if(/^(?:SELECT|WITH|INSERT|UPDATE|DELETE)\b/i.test(text))return "sql";
  if(/(?:^|\n)\s*(?:from\s+\w+\s+import|import\s+\w+|def\s+\w+\s*\(|class\s+\w+|[A-Za-z_]\w*\s*=|(?:return|for|if|try)\b)/.test(text))return "python";
  return "text";
}
function makeCodePanel(source,language="",closed=true,checkStandalone=true,actions={}){
  const panel=node("div","","chatCode");
  const header=node("div","","chatCodeHeader");
  language=inferAnswerLanguage(source,language);
  header.append(node("small","코드 답변 · "+(language||"TEXT").toUpperCase()));
  const copy=node("button",closed?(actions.copy||"복사"):"미완성 코드");copy.type="button";copy.disabled=!closed;
  copy.onclick=async()=>{if(!closed)return;try{await navigator.clipboard.writeText(source);copy.textContent="복사 완료";}catch(e){notice(e.message);}};
  header.append(copy);
  if(closed&&checkStandalone){
    const save=node("button",actions.save||"저장");
    save.type="button";
    const ext=language.toLowerCase()==="python"?"py":language.replace(/[^a-z0-9]/gi,"")||"txt";
    save.onclick=()=>downloadFile(actions.path||(actions.base||"reply")+"."+ext,source,"text/plain;charset=utf-8");
    header.append(save);
  }
  const pre=node("pre",source);
  const aliases={python:"Python",py:"Python",json:"JSON",javascript:"JavaScript",js:"JavaScript",typescript:"JavaScript",ts:"JavaScript",sql:"SQL",html:"HTML",xml:"HTML",css:"CSS",csv:"CSV",tsv:"TSV"};
  const lang=aliases[String(language).toLowerCase()];
  if(lang){try{renderSyntax(source,lang,pre);}catch{pre.textContent=source;}}
  panel.append(header,pre);
  if(!closed){panel.classList.add("incompleteCode");panel.append(node("div","미완성 답변 · 복사 및 적용 보류","codeDiagnostic error"));}
  if(checkStandalone&&["Python","JSON"].includes(lang)&&source.length<=160000){
    const status=node("div","독립 코드 문법 검사 중…","codeDiagnostic");panel.append(status);
    api("syntax-check",{path:lang==="Python"?"reply.py":"reply.json",code:source}).then(result=>{
      const e=result.errors?.[0];
      if(e){status.classList.add("error");status.replaceChildren(errorPanel({code:603,title:"코드 문법 검사",action:"syntax-check",location:e.line+"행",hint:"부분 코드라면 전체 파일에서 검사하세요."},e.message));try{renderSyntax(source,lang,pre,result.errors||[]);}catch{}}
      else status.textContent=closed?"문법 오류 없음 · 실행 미검증":"문법상 오류 없음 · 답변 미완성";
    }).catch(error=>{status.replaceChildren(errorPanel(error.info||{code:699,title:"문법 검사 미완료",action:"syntax-check"},error.message));});
  }
  return panel;
}
function detectCode(text){
  const source=text.trimStart();
  if(/^(?:from [\w.]+ import |import [\w.]+(?:\s|$)|(?:async )?def \w+\s*\(|class \w+\s*[:(]|print\(|[a-zA-Z_]\w*\s*=(?!=))/.test(source))return "python";
  if(/^(?:SELECT\s+|WITH\s+\w+\s+AS\s*\(|INSERT INTO\s+|UPDATE\s+\S+\s+SET\s+|CREATE TABLE\s+|DELETE FROM\s+)/i.test(source))return "sql";
  if(/^<(?:!doctype html|[a-z][\w:-]*(?=[\s/>]))/i.test(source))return "html";
  if(/^[{[]/.test(source)&&source.length<=160000){
    try{JSON.parse(source);return "json";}catch{}
  }
  return "";
}
function chatAnswer(text,incomplete=false,user=false){
  const content=node("div","","msg");
  const pattern=/```([^\n`]*)\r?\n([\s\S]*?)(```|$)/g;
  let last=0;
  function plain(value){
    if(value)content.append(node("div",user?value:formatChatProse(value),"chatProse"));
  }
  function prose(value){
    if(!value)return;
    // Only infer a language for plain replies. Explicit fences already define boundaries.
    if(text.includes("```"))return plain(value);
    let language=detectCode(value);
    if(!language){
      const start=value.search(/^(?:from [\w.]+ import |import [\w.]+(?:\s|$)|(?:async )?def \w+\s*\(|class \w+\s*[:(]|print\(|SELECT\s+|<!doctype html|<[a-zA-Z][\w:-]*[ >])/m);
      if(start<0||!(language=detectCode(value.slice(start))))return plain(value);
      plain(value.slice(0,start));
      value=value.slice(start);
    }
    let end=value.length;
    if(language==="html"&&value.includes("</")){
      const after=value.lastIndexOf(">")+1;
      if(after&&/^\s+(?:(?:JSON|CSV|Python|리스트))?[가-힣]/i.test(value.slice(after)))end=after;
    }else if(language==="python"){
      const after=value.search(/^[가-힣][^\r\n]*(?:주세요|합니다|해줘|됩니다|인가요|주세요\.|합니다\.|됩니다\.|\?)\s*$/m);
      if(after>0&&!value.includes('"""')&&!value.includes("\x27\x27\x27"))end=after;
    }
    content.append(makeCodePanel(value.slice(0,end),language,!incomplete,!user));
    plain(value.slice(end));
  }
  for(const match of text.matchAll(pattern)){
    prose(text.slice(last,match.index));
    content.append(makeCodePanel(match[2],match[1].trim(),match[3]==="```"&&!incomplete,!user));
    last=match.index+match[0].length;
  }
  prose(text.slice(last));
  return content;
}
function recentConversation(){
  return agentMessages.filter(msg=>!msg.localOnly&&(msg.role==="user"||msg.ai))
    .slice(-8).map(msg=>({role:msg.role==="user"?"user":"assistant",
      content:(msg.text+(msg.example?"\n"+msg.example:"")).slice(0,2500)}));
}
let chatWait=null;
function shouldRevealChunk(text, shown, elapsed){
  if(typeof text!=="string"||text.length<=shown)return false;
  const added=text.slice(shown);
  // Never animate individual characters. Reveal useful chunks at natural
  // boundaries, or periodically if the model produces a long sentence.
  return added.length>=96 || (added.length>=24 && /[.!?。！？\n]\s*$/.test(added))
    || (added.length>=16 && elapsed>=3500);
}
function beginChatWait(label, canStop=true, requestId="", pollModel=true){
  const bubble=node("div","","bubble bot chatWaiting");
  bubble.id="chatWaiting";
  const dots=node("span","","waitingDots");
  dots.setAttribute("aria-hidden","true");
  dots.append(node("i",""),node("i",""),node("i",""));
  const title=node("span",label,"waitingTitle");
  title.setAttribute("role","status");
  const elapsed=node("small","경과 0초","waitingElapsed");
  const preview=node("div","","waitingPreview");
  preview.hidden=true;
  bubble.append(dots,title,elapsed,preview);
  const progress=node("small","","waitingElapsed");
  bubble.insertBefore(progress,preview);
  const start=performance.now();
  const task={bubble,title,elapsed,preview,progress,requestId,start,lastReveal:start,shown:0,display:requestId?"complete":$("chatDisplay").value,polling:false,stopping:false,timer:null};
  chatWait=task;
  $("teamProgress").hidden=false;
  $("teamStage").textContent=label;
  $("teamStop").hidden=!canStop;
  $("teamStop").disabled=false;
  $("chatSend").disabled=true;
  $("chatSend").textContent="응답 대기 중…";
  $("thread").setAttribute("aria-busy","true");
  task.timer=setInterval(async()=>{
    if(chatWait!==task)return;
    task.elapsed.textContent="경과 "+Math.floor((performance.now()-task.start)/1000)+"초";
    if(!pollModel||task.polling||task.stopping)return;
    task.polling=true;
    try{
      const state=await api("engine-phi-status",{request_id:requestId,brief:true,preview:task.display!=="complete"});
      if(chatWait===task&&!task.stopping){
        const split=state.stage?.includes(" · 분할 ") ? state.stage.slice(state.stage.indexOf(" · 분할 ")+3):"";
        const phase=[split,state.phase].filter(Boolean).join(" · ");
        $("teamStage").textContent=phase||state.stage||label;
        if(phase)task.title.textContent=phase;
        const metrics=state.metrics||{};
        if(Number.isFinite(metrics.generation_id)&&metrics.generation_id!==task.generationId){
          task.generationId=metrics.generation_id;
          task.shown=0;
          task.lastReveal=performance.now();
          task.preview.textContent="";
          task.preview.hidden=true;
          task.progress.textContent="";
        }
        if(Number.isFinite(metrics.generated_chars)){
          task.progress.textContent=(metrics.structured?"수정안 · ":"현재 응답 · ")+metrics.generated_chars.toLocaleString()+"자 생성";
        }
        const now=performance.now();
        if(task.display!=="complete"&&requestId&&!metrics.structured&&shouldRevealChunk(state.partial,task.shown,now-task.lastReveal)){
          const thread=$("thread");
          const follow=thread.scrollHeight-thread.clientHeight-thread.scrollTop<80;
          task.preview.hidden=false;
          task.preview.textContent=formatChatPreview(state.partial);
          task.shown=state.partial.length;
          task.lastReveal=now;
          if(follow)thread.scrollTop=thread.scrollHeight;
        }
      }
    }catch{ /* The request itself handles errors. */ }
    finally{task.polling=false;}
  },1000);
  drawThread(true);
  return task;
}
function finishChatWait(task){
  if(chatWait!==task)return;
  clearInterval(task.timer);
  chatWait=null;
  answeringPath="";questionBar();drawTabs();updateQuestionModes();
  task.bubble.remove();
  $("thread").removeAttribute("aria-busy");
  $("teamProgress").hidden=true;
  $("teamStage").textContent="";
  $("teamStop").hidden=false;
  $("teamStop").disabled=false;
  $("chatSend").disabled=false;
  $("chatSend").textContent="보내기";
}
function manualCandidateLocation(source, old){
  if(typeof old!=="string"||!old.trim())return "원문 위치 확인 불가";
  const ranges=new Set();
  for(let at=source.indexOf(old);at!==-1;at=source.indexOf(old,at+1)){
    const first=source.slice(0,at).split("\n").length;
    const last=first+old.slice(0,-1).split("\n").length-1;
    ranges.add(first===last?first+"행":first+"~"+last+"행");
    if(ranges.size>5)return "동일 원문 후보 6곳 이상 · 직접 확인";
  }
  if(!ranges.size)return "질문 당시 원문에서 일치하는 위치를 찾지 못했습니다.";
  return (ranges.size===1?"질문 당시 원문 ":"질문 당시 원문 후보 ")+[...ranges].join(", ");
}
function diagnosticControls(box,msg){
  const d=msg.diagnostic;
  const controls=node("div","","mergeActions");
  if(d.path&&d.line){
    const jump=node("button",d.line+"행으로 이동");
    jump.type="button";
    jump.onclick=async()=>{
      try{
        if(openPath!==d.path&&!await openFile(d.path))return;
        const lines=editorText().split("\n");
        if(lines[d.line-1]!==d.anchor)return notice("코드가 변경되었습니다. 다시 진단하세요.");
        const start=lines.slice(0,d.line-1).reduce((n,s)=>n+s.length+1,0);
        jumpProblem({start,end:start+d.anchor.length,line:d.line});
      }catch(e){notice(e.message);}
    };
    controls.append(jump);
  }
  if(d.signature){
    const choice=node("select");
    choice.setAttribute("aria-label","실제로 해결된 방법");
    d.actions.forEach((label,i)=>choice.add(new Option(label,String(i))));
    choice.value=String(msg.action||0);
    choice.disabled=!!msg.confirmed;
    controls.append(choice);
    const done=node("button",msg.confirmed?"해결 확인됨":"실행 후 해결 확인");
    done.type="button";
    done.disabled=!!msg.confirmed;
    done.onclick=async()=>{
      done.disabled=true;
      try{
        msg.action=Number(choice.value);
        await api("diagnosis-confirm",{signature:d.signature,action:msg.action});
        choice.disabled=true;
        msg.confirmed=true;
        done.textContent="해결 확인됨";
      }catch(e){done.disabled=false;notice(e.message);}
    };
    controls.append(done);
  }
  const more=node("button","AI 추가 질문 준비");
  more.type="button";
  more.onclick=()=>{
    if($("prompt").value.trim())return notice("먼저 작성 중인 질문을 확인하세요.");
    $("prompt").value="AI: "+(d.signature||"오류")+" 해결 방법을 더 자세히 설명해줘";
    $("prompt").focus();
    notice("원본 로그는 첨부하지 않았습니다. 엔진과 질문을 확인 후 보내세요.");
  };
  controls.append(more);
  box.append(controls);
}

let diagnosing=false;
async function localDiagnosis(ctx,question,log){
  const focus=ctx.editable&&!ctx.clipped&&/\.py$/i.test(ctx.path)?ctx.path:"";
  const d=await api("diagnose",{explicit:true,log:[question,log].join("\n"),focus,source:focus?ctx.text:"",
    review:/(?:코드\s*)?(?:수정해|고쳐|수정안\s*(?:작성|만들|보여|제시)|병합해)/.test(question)
      &&!/(설명만|분석만|해결\s*방법만|(?:수정|변경|병합)\s*(?:하지|없이|말고))/.test(question)});
  const bot={role:"bot",text:d.text||"로컬 진단 · 일치하는 유형이 없습니다. 마지막 예외명과 파일 위치를 확인하세요.",diagnostic:d};
  if(d.merge_spans?.length){
    bot.merge=checkedMerge(d,{focus,source_scope:"file",code:ctx.text});
    bot.diff=d.diff;
  }
  agentMessages.push({role:"user",text:"[로컬 오류 진단 요청]",localOnly:true},bot);
  if($("prompt").value===question)$("prompt").value="";
  if($("pyLog").value===log)$("pyLog").value="";
  drawThread(true);
}

function drawThread(forceBottom=false){
  const thread=$("thread");
  const oldTop=thread.scrollTop;
  const follow=forceBottom||thread.scrollHeight-thread.clientHeight-oldTop<48;
  if(agentMessages.length>20) agentMessages.splice(0,agentMessages.length-20);
  const seed=agentMessages.length?agentMessages:[{role:"bot",text:"안녕하세요. 로컬 업무 AI PyNote입니다. Python, pandas, Selenium, SQL, 데이터 수집이나 업무 관련 질문을 입력해 주세요. 이전 질문에 이어서 대화할 수 있습니다."}];
  $("thread").replaceChildren(...seed.map(msg=>{
    if(msg.bubble&&msg.displayApplied===msg.applied)return msg.bubble;
    const box=node("div","","bubble "+msg.role);
    msg.bubble=box;
    msg.displayApplied=msg.applied;
    if(msg.origin){
      const back=node("button","↗ "+msg.origin,"originLink");
      back.type="button";back.title="질문한 파일 열기";
      back.onclick=()=>openFile(msg.origin).catch(error=>notice(error.message));
      box.append(back);
    }
    if(msg.diagnostic)diagnosticControls(box,msg);
    if(msg.errorInfo)box.append(errorPanel(msg.errorInfo,msg.errorMessage||""));
    if(msg.ai){
      box.append(node("small","로컬 AI · "+(msg.model||"PyNote"),"aiLabel"));
      const m=msg.metrics||{}, stats=[];
      if(m.cache_status)stats.push(m.cache_status);
      if(Number.isFinite(m.total_seconds))stats.push("서버 전체 "+m.total_seconds.toFixed(2)+"초");
      if(Number.isFinite(m.effective_threads))stats.push("스레드 "+m.effective_threads+"개");
      if(Number.isFinite(m.input_tokens))stats.push("입력 "+m.input_tokens+"토큰");
      if(Number.isFinite(m.generated_tokens))stats.push("생성 "+m.generated_tokens+"토큰");
      if(m.continuation_parts>1)stats.push("분할 "+m.continuation_parts+"회 · "+(m.continuation_incomplete?"병합 미완료":"병합 완료"));
      if(Number.isFinite(m.load_seconds))stats.push("모델 준비 "+m.load_seconds.toFixed(1)+"초");
      if(Number.isFinite(m.prompt_seconds))stats.push("입력 분석 "+m.prompt_seconds.toFixed(1)+"초");
      if(Number.isFinite(m.generation_seconds))stats.push("생성 "+m.generation_seconds.toFixed(1)+"초");
      if(Number.isFinite(m.tokens_s))stats.push(m.tokens_s.toFixed(1)+" 토큰/초");
      if(stats.length)box.append(node("small",stats.join(" · "),"aiLabel"));
      if(msg.sourceStatus)box.append(node("small",msg.sourceStatus,"aiLabel"));
      box.append(chatAnswer(msg.text,msg.metrics?.finish_reason==="length"));
    }else if(msg.role==="bot")box.append(chatAnswer(msg.text||"",msg.metrics?.finish_reason==="length"));
    else box.append(chatAnswer(msg.text||"",false,true));
    for(const question of msg.guideQuestions||[]){
      const ask=node("button",question); ask.type="button";
      ask.onclick=()=>{$("prompt").value=question; $("prompt").focus();};
      box.append(ask);
    }
    for(const item of msg.guideImages||[]){
      if(typeof item.url!=="string"||!item.url.startsWith("/guide-image/"))continue;
      const figure=node("figure","");
      const img=node("img",""); img.src=webPrefix+item.url; img.alt=item.label; img.loading="lazy"; img.style.maxWidth="100%";
      const link=node("a",item.label); link.href=webPrefix+item.url; link.target="_blank"; link.rel="noopener noreferrer";
      figure.append(img,link); box.append(figure);
    }
    if(msg.journalStatus)box.append(node("small",msg.journalStatus,"aiLabel"));
    appendReplyFiles(box,msg);
    if(msg.manualCandidates?.length){
      const section=node("div","","manualReview");
      section.append(node("strong","수동 병합용 수정 코드 · 자동 적용 안 함"),node("small","원본 위치 또는 문법 검증을 통과하지 못했습니다. 받은 수정 코드와 당시 원문을 복사해 직접 맞추세요.","aiLabel"));
      if(typeof msg.manualBase==="string"&&msg.manualBase){
        const copyBase=node("button","당시 원문 복사");
        copyBase.type="button";
        copyBase.onclick=async()=>{try{await navigator.clipboard.writeText(msg.manualBase);copyBase.textContent="복사 완료";}catch(e){notice(e.message);}};
        section.append(copyBase);
        if(msg.manualBase.length<=8000)section.append(makeCodePanel(msg.manualBase,"python",true));
      }
      for(const [i,item] of msg.manualCandidates.entries()){
        if(typeof item.new!=="string")continue;
        const location=manualCandidateLocation(msg.manualBase||"",item.old);
        section.append(node("p",[msg.target||msg.origin,location].filter(Boolean).join(" · ")));
        const old=node("details","");old.append(node("summary",`변경 ${i+1} · 원문 조각`),makeCodePanel(item.old||"",item.language||"python",true,false));
        section.append(old);
        section.append(node("small",`변경 ${i+1} · 받은 수정 코드`,"aiLabel"));
        if(item.new) section.append(makeCodePanel(item.new,item.language||"python",true,false));
        else section.append(node("p","삭제 제안 · 기존 코드 위치를 직접 확인하세요."));
      }
      box.append(section);
    }
    if(msg.metrics?.unmatched_fragment){const fragment=node("details","");fragment.append(node("summary","연결되지 않은 추가 답변 · 수동 검토"),node("pre",msg.metrics.unmatched_fragment));box.append(fragment);}
    if(msg.merge?.spans?.length){
      const preview=node("details","","manualReview");
      preview.open=true;
      preview.append(node("summary","수정 코드 · 기존 서식 기준"),node("small","아래 코드는 Diff 및 편집기 병합에 사용하는 동일한 수정 내용입니다.","aiLabel"));
      for(const [i,span] of msg.merge.spans.entries()){
        preview.append(node("small","변경 "+(i+1),"aiLabel"));
        if(span.new)preview.append(makeCodePanel(span.new,msg.merge.target?.split(".").pop()||"python",true,false));
        else preview.append(node("p","해당 원문 삭제"));
      }
      box.append(preview);
    }
    if(msg.diff) box.append(diffNode(msg.diff,msg.merge?{target:msg.merge.target,after:!!msg.applied,expected:msg.applied?msg.merge.merged:msg.merge.base}:{}));
    if(msg.merge){
      const controls=node("div","","mergeActions");
      controls.append(node("small",msg.applied?"편집기 병합 완료 · 저장은 Ctrl+S":"원문·문법 검사 통과 · 동작 미검증 · "+msg.merge.target,"aiLabel"));
      const apply=node("button",msg.applied?"병합 되돌리기":"수정안 병합하기",msg.applied?"":"solid");
      apply.type="button";
      apply.onclick=async()=>{
        try{
          if(openPath!==msg.merge.target&&!await openFile(msg.merge.target))return;
          if(msg.applied)undoMergeProposal(msg);else applyMergeProposal(msg);
        }catch(error){notice(error.message);}
      };
      controls.append(apply);
      box.append(controls);
    }
    if(msg.proposal&&!msg.applied){
      const apply=node("button",msg.reviewOnly?"편집기에 적용":"적용","solid");
      apply.type="button";
      apply.onclick=()=>applyChange(msg).catch(error=>notice(error.message));
      box.append(apply);
    }
    return box;
  }));
  if(chatWait)thread.append(chatWait.bubble);
  thread.scrollTop=follow?thread.scrollHeight:oldTop;
}
async function openFile(path, force, search=false){
  const id=++navigationId;
  if(path===openPath && !(search&&fileClipped)){
    selectFolder(path.split("/").slice(0,-1).join("/"));
    await revealPath(path);
    return true;
  }

  const state=tabStates.get(path);
  const data=state?.dirty?{code:state.base,revision:state.revision,editable:true}:await api("view",{path,search:search&&!state?.full,full:!!state?.full});
  if(id!==navigationId)return false;
  rememberTab();
  const text=data.note?`${path}\n파일 크기: ${Number(data.bytes||0).toLocaleString()} bytes\n${data.note}`:data.code||"";
  tabStates.delete(path);
  setEditor(path, state?.dirty?state.text:text, data.clipped, data.revision, data.editable!==false);
  if(state&&(state.dirty||state.revision===data.revision)){
    const v=$("codeview");
    if(state.dirty){
      diskText=state.base;editorDirty=true;lineNumbers(state.text);markTab();
    }
    v.setSelectionRange(state.start,state.end);
    v.scrollTop=state.top;v.scrollLeft=state.left;syncCodeScroll();updateEditorPosition();
  }
  $("tabs").querySelector(".tabon")?.scrollIntoView({block:"nearest",inline:"nearest"});
  await revealPath(path);
  return openPath===path;
}
function selectedLines(full=false){
  const view=$("codeview");
  const text=view.value.slice(view.selectionStart, view.selectionEnd);
  if(!text.trim()) return null;
  const start=view.value.slice(0, view.selectionStart).split("\n").length;
  const end=view.value.slice(0, Math.max(view.selectionStart,view.selectionEnd-1)).split("\n").length;
  return {text:full?text:text.slice(0,1500), start, end, path:openPath, from:view.selectionStart, to:view.selectionEnd};
}
async function ensureFiles(){
  if(!fileIndex) fileIndex=(await api("files")).paths||[];
  return fileIndex;
}
async function openPalette(){
  await ensureFiles();
  $("palette").hidden=false;
  $("paletteInput").value="";
  $("paletteInput").focus();
  renderPalette("");
}
function renderPalette(query){
  const needle=query.trim().toLowerCase();
  const found=(fileIndex||[]).filter(path=>path.toLowerCase().includes(needle)).slice(0,30);
  $("paletteList").replaceChildren(...found.map((path,index)=>{
    const choice=node("button", path, index===0?"on":"");
    choice.type="button";
    choice.onmousedown=event=>{
      event.preventDefault();
      $("palette").hidden=true;
      openFile(path).catch(error=>notice(error.message));
    };
    return choice;
  }));
}
let globalFind=false, searchId=0;
function showFinder(project=false){
  globalFind=project;
  $("findInput").placeholder=project?"프로젝트 전체 코드 검색":"현재 파일에서 찾기";
  $("findProject").classList.toggle("solid",project);
  $("findNext").classList.toggle("solid",!project);
  ++searchId;
  $("findHits").replaceChildren();
  $("finder").hidden=false;
  $("findInput").focus();
  $("findInput").select();
}
function findInFile(){
  const needle=$("findInput").value;
  if(!needle) return;
  const hay=editorText();
  const from=$("codeview").selectionEnd;
  const lower=hay.toLowerCase();
  let at=lower.indexOf(needle.toLowerCase(), from);
  if(at<0) at=lower.indexOf(needle.toLowerCase());
  if(at<0){ notice("현재 파일에 없습니다."); return; }
  $("codeview").focus();
  const code=$("codeview");
  code.setSelectionRange(at, at+needle.length);
  const line=hay.slice(0,at).split("\n").length;
  const rowHeight=parseFloat(getComputedStyle(code).lineHeight);
  code.scrollTop=Math.max(0,(line-3)*rowHeight);
}
$("searchAll").onclick=()=>showFinder(true);
$("findClose").onclick=()=>{$("finder").hidden=true;++searchId;};
$("findInput").oninput=()=>{++searchId;$("findHits").replaceChildren();};
async function findInProject(offset=0){
  const query=$("findInput").value.trim();
  if(!query)return showFinder(true);
  if(!offset)showFinder(true);
  const id=++searchId, results=$("findHits");
  const loading=node("small","저장된 코드 검색 중…");
  results.append(loading);
  let data;
  try{data=await api("grep",{query,offset});}finally{loading.remove();}
  if(id!==searchId)return;
  const status=results.querySelector("small")||node("small","");
  status.textContent="일치한 줄 "+(offset+data.hits.length)+(data.more?"개 이상":"개")+
    (data.skipped?" · 크기·인코딩 등으로 제외 "+data.skipped+"개":"");
  results.prepend(status);
  for(const hit of data.hits){
    const choice=node("button","");
    choice.type="button";
    choice.append(node("strong",hit.path+":"+hit.line),node("span",hit.text));
    choice.title=hit.path+":"+hit.line+"  "+hit.text;
    choice.onclick=async()=>{
      try{
        if(!await openFile(hit.path,false,true))return;
        const row=editorText().split("\n")[hit.line-1]||"";
        const pos=row.toLowerCase().indexOf(query.toLowerCase());
        if(pos<0)return notice("열린 내용이 검색 당시와 다릅니다. 다시 검색하세요.");
        jumpDiffLine(hit.line,hit.path);
        const start=editor.selectionStart+pos;
        editor.setSelectionRange(start,start+query.length);

      }catch(error){notice(error.message);}
    };
    results.append(choice);
  }
  if(data.more){
    const more=node("button","다음 100개 보기");
    more.onclick=()=>{more.remove();findInProject(offset+data.hits.length).catch(e=>notice(e.message));};
    results.append(more);
  }
}
let pendingSelection=null;
let autoRowPrefix="";
let autoRowPath="";
function updateQuestionModes(){
  const scope=$("sourceScope").value;
  const explain=scope==="selection"&&$("codeIntent").value==="explain";
  const mode=explain?"none":scope==="indexed"?"selection":scope;
  for(const button of $("questionModes").querySelectorAll("button")){
    button.setAttribute("aria-pressed",String(button.dataset.scope===mode));
    button.disabled=!!answeringPath||!!pinned;
  }
  const picked=pinned?.selection||pendingSelection;
  const path=pinned?.path||openPath;
  if(explain&&picked){
    $("questionScopeStatus").textContent=picked.path+" · "+picked.start+"~"+picked.end+"행 · 원인 분석만 · 원본 변경 없음";
    return;
  }
  $("questionScopeStatus").textContent=mode==="selection"?(picked?`${picked.path} · ${picked.start}~${picked.end}라인 · 수정안 검토 후 병합`:"코드를 드래그하거나 라인 번호를 입력하세요."):mode==="file"?(path?`${path} · 전체 코드 · 수정안 검토 후 병합`:"Python 파일을 먼저 열어 주세요."):"일반 질문 · 원본 변경 없음";
}
$("questionModes").onclick=event=>{
  const button=event.target.closest("button[data-scope]");
  if(!button||button.disabled)return;
  const scope=button.dataset.scope;
  if(scope!=="none"&&(!openPath||!fileEditable||fileClipped||!/\.py$/i.test(openPath)))return notice("편집 가능한 전체 Python 파일을 먼저 열어 주세요.");
  $("chatMode").value="ai";
  $("autoMerge").checked=false;
  if(scope==="none"&&pendingSelection?.path===openPath&&$("sourceScope").value==="selection"&&$("codeIntent").value!=="explain"){
    $("codeIntent").value="explain";
    updateQuestionModes();
    $("prompt").focus();
    return;
  }
  $("codeIntent").value="auto";
  if(scope==="selection"&&captureDraggedRows()){
    $("prompt").focus();$("prompt").setSelectionRange($("prompt").value.length,$("prompt").value.length);return;
  }
  clearAutoRowPrefix();pendingSelection=null;
  $("sourceScope").value=scope;
  drawMentions();$("prompt").focus();
};
function clearAutoRowPrefix(){
  const prompt=$("prompt");
  if(autoRowPrefix&&prompt.value.startsWith(autoRowPrefix))prompt.value=prompt.value.slice(autoRowPrefix.length);
  autoRowPrefix="";autoRowPath="";
}
function captureDraggedRows(){
  if(pinned||answeringPath||!fileEditable||fileClipped||!openPath||!/\.py$/i.test(openPath))return false;
  const picked=selectedLines(true);
  if(!picked)return false;
  const source=editorText();
  const from=picked.from===0?0:source.lastIndexOf("\n",picked.from-1)+1;
  const next=source.indexOf("\n",picked.to-1);
  const to=next<0?source.length:next+1;
  const start=source.slice(0,from).split("\n").length;
  const end=source.slice(0,to-1).split("\n").length;
  pendingSelection={path:openPath,from,to,start,end,text:source.slice(from,to)};
  clearAutoRowPrefix();
  autoRowPrefix=(start===end?String(start):start+"~"+end)+"라인에서 ";
  autoRowPath=openPath;
  const prompt=$("prompt");
  prompt.value=autoRowPrefix+prompt.value;
  $("chatMode").value="ai";
  $("codeIntent").value="auto";
  $("autoMerge").checked=false;
  $("sourceScope").value="selection";
  drawMentions();
  return true;
}
$("codeview").addEventListener("mouseup",event=>{
  if(event.button===0)captureDraggedRows();
});
$("codeview").addEventListener("keyup",event=>{
  if(event.shiftKey&&["ArrowUp","ArrowDown","ArrowLeft","ArrowRight","Home","End","PageUp","PageDown"].includes(event.key))captureDraggedRows();
});
const editor=$("codeview"), hints=$("editorHints");
let hintTimer, hintVersion=0, hintIndex=0;
const pythonHints={
  requests:["get(url, timeout=30)","post(url, json=data, timeout=30)","Session()"],
  response:["raise_for_status()","json()","content","text","status_code"],
  soup:["select('')","select_one('')","find_all('')","get_text(strip=True)"],
  pd:["DataFrame(data)","read_html(html)","json_normalize(data)","concat(frames, ignore_index=True)"],
  df:["drop_duplicates()","fillna('')","rename(columns={})","to_dict('records')"],
  json:["loads(text)","dumps(data, ensure_ascii=False, indent=2)"],
  bot:["wait_for_page_load()","find_element(By.ID, '')","find_elements(By.CSS_SELECTOR, '')","click_element(By.ID, '')"],
  "":["import requests","import pandas as pd","from bs4 import BeautifulSoup","from das_common import das_common","def collect(url):","return ","raise ","print()"]
};
function closeHints(){
  clearTimeout(hintTimer);
  hintVersion++;
  hints.hidden=true;
  hints.replaceChildren();
}
$("commentClose").onclick=()=>$("commentBox").close();
$("showComments").onclick=async()=>{
  if(!/\.py$/i.test(openPath))return notice("Python 파일을 먼저 열어 주세요.");
  const code=editor.value;
  const data=await api("comments",{code});
  if(code!==editor.value)return;
  const list=$("commentList"),filter=$("commentFilter");
  filter.value="";
  filter.oninput=()=>{
    const hits=data.notes.filter(note=>note.text.toLowerCase().includes(filter.value.toLowerCase()));
    list.replaceChildren(node("small",hits.length+"개"+(data.partial?" · 구문 오류 이전까지 표시":"")));
    for(const note of hits){
      const button=node("button",note.line+"행 · "+note.text);
      button.onclick=()=>{
        $("commentBox").close();
        editor.focus();
        const lines=code.split("\n");
        const start=lines.slice(0,note.line-1).reduce((pos,line)=>pos+line.length+1,0);
        editor.setSelectionRange(start,start+lines[note.line-1].length);
        editor.scrollTop=Math.max(0,(note.line-4)*parseFloat(getComputedStyle(editor).lineHeight));
      };
      list.append(button);
    }
  };
  $("commentBox").onclose=()=>{filter.oninput=null;list.replaceChildren();};
  filter.oninput();
  $("commentBox").showModal();
  filter.focus();
};
function commentLines(){
  if(editor.readOnly||!/\.py$/i.test(openPath))return;
  const src=editor.value, from=editor.selectionStart, to=editor.selectionEnd;
  const begin=src.lastIndexOf("\n",from-1)+1;
  const next=src.indexOf("\n",to>from&&src[to-1]==="\n"?to-1:to);
  const end=next<0?src.length:next;
  const lines=src.slice(begin,end).split("\n");
  const remove=lines.every(line=>!line.trim()||/^\s*#/.test(line));
  const edited=lines.map(line=>!line.trim()?line:remove?line.replace(/^(\s*)# ?/,"$1"):line.replace(/^(\s*)/,"$1# ")).join("\n");
  editor.setRangeText(edited,begin,end,"select");
  editor.dispatchEvent(new Event("input"));
}
async function showHints(force){
  closeHints();
  if(editor.readOnly||!/\.py$/i.test(openPath)||editor.selectionStart!==editor.selectionEnd||document.activeElement!==editor)return;
  const pos=editor.selectionStart,version=hintVersion,src=editor.value;
  const prefix=src.slice(Math.max(0,pos-120),pos).match(/[\w.가-힣]+$/)?.[0]||"";
  const [term,receiver=""]=prefix.split(".").reverse();
  if(!force&&term.length<2&&!receiver)return;
  const options=new Map();
  for(const item of Object.hasOwn(pythonHints,receiver)?pythonHints[receiver]:[])if(item.startsWith(term))options.set(item,"Python");
  if(!receiver&&term.length>=2){
    for(const match of src.matchAll(/\b[a-zA-Z_]\w*/g)){
      if(match[0].startsWith(term)&&match[0]!==term)options.set(match[0],"현재 파일");
      if(options.size>=8)break;
    }
  }
  if(force&&prefix){
    const data=await api("complete",{prefix,code:src});
    if(version!==hintVersion||pos!==editor.selectionStart||editor.value!==src)return;
    for(const item of data.choices)options.set(item.text,item.reference);
  }
  for(const [text,ref] of [...options].slice(0,10)){
    const option=node("button",text+" · "+ref);
    option.type="button";
    option.onmousedown=e=>e.preventDefault();
    option.onclick=()=>{
      if(version!==hintVersion||src!==editor.value||pos!==editor.selectionStart)return closeHints();
      editor.setRangeText(text,pos-term.length,pos,"end");
      editor.dispatchEvent(new Event("input"));
      editor.focus();
    };
    hints.append(option);
  }
  hintIndex=0;
  hints.hidden=!options.size;
  hints.firstChild?.classList.add("chosen");
}
editor.addEventListener("input",e=>{
  closeHints();
  if(!e.isComposing&&e.inputType==="insertText")hintTimer=setTimeout(()=>showHints(false),320);
});
editor.addEventListener("blur",closeHints);
editor.addEventListener("click",closeHints);
editor.addEventListener("keydown",e=>{
  if(e.isComposing)return;
  const ctrl=e.ctrlKey||e.metaKey;
  if(ctrl&&e.code==="Slash"){
    e.preventDefault();commentLines();return;
  }
  if(ctrl&&e.code==="Space"){
    e.preventDefault();showHints(true).catch(err=>notice(err.message));return;
  }
  if(!hints.hidden&&editor.selectionStart===editor.selectionEnd&&!e.shiftKey&&["ArrowDown","ArrowUp","Tab","Escape"].includes(e.key)){
    e.preventDefault();e.stopImmediatePropagation();
    if(e.key==="Escape")return closeHints();
    if(e.key==="Tab")return hints.children[hintIndex].click();
    hints.children[hintIndex].classList.remove("chosen");
    hintIndex=(hintIndex+(e.key==="ArrowDown"?1:-1)+hints.children.length)%hints.children.length;
    hints.children[hintIndex].classList.add("chosen");
    hints.children[hintIndex].scrollIntoView({block:"nearest"});
  }else closeHints();
},true);

function focusChat(){
  if(pinned)releasePin();
  const ai=$("chatMode").value==="ai";
  if(ai&&captureDraggedRows()){
    $("prompt").focus();$("prompt").setSelectionRange($("prompt").value.length,$("prompt").value.length);return;
  }
  pendingSelection=selectedLines(ai);
  if(ai){
    if(!openPath||!fileEditable){pendingSelection=null;$("sourceScope").value="none";}
    else $("sourceScope").value=pendingSelection?"selection":/\.py$/i.test(openPath)?"indexed":"file";
  }else if(openPath)addMention(openPath);
  drawMentions();
  $("prompt").focus();
}
$("sourceScope").onchange=()=>{
  if($("sourceScope").value==="selection"){
    pendingSelection=selectedLines(true);
    if(!pendingSelection)notice("편집기에서 코드 범위를 선택한 후 Ctrl+L을 누르세요.");
  }else pendingSelection=null;
  drawMentions();
};
$("openFull").onclick=async()=>{
  const path=openPath, id=++navigationId, v=$("codeview");
  const start=v.selectionStart,end=v.selectionEnd,top=v.scrollTop;
  try{
    const data=await api("view",{path,full:true});
    if(id!==navigationId||path!==openPath||editorDirty)return;
    if(!data.editable||data.clipped||!data.revision)return notice("전체 편집은 지원되는 2MB 이하 Python 파일만 가능합니다.");
    setEditor(path,data.code,false,data.revision,true);
    v.setSelectionRange(start,end);
    v.scrollTop=top;syncCodeScroll();
    notice("전체 원문을 열었습니다. 필요한 범위를 선택해 질문하세요.");
  }catch(error){notice(error.message);}
};
async function saveEditor(){
  if(!openPath||!fileEditable||fileClipped) return;
  const code=editorText();
  const path=openPath;
  const saved=await api("save",{path,code,revision:diskRevision});
  if(saved.learning_synced===false)notice("저장 완료 · 학습 색인 갱신 실패. 다시 동기화하세요.");
  if(pinned?.path===path&&pinned.text===code){pinned.revision=saved.revision;pinned.saved=code;}
  if(path!==openPath){
    const state=tabStates.get(path);
    if(state?.dirty){
      state.base=code;state.revision=saved.revision;state.dirty=state.text!==code;drawTabs();
    }
    return;
  }
  diskRevision=saved.revision;
  diskText=code;
  editorDirty=editorText()!==diskText;
  if(fileIndex&&/\.py$/i.test(openPath)&&!fileIndex.includes(openPath)) fileIndex.push(openPath);
  markTab();
  if(/\.py$/i.test(path))$("sourceSyncStatus").textContent=saved.index_synced?"저장본 색인 동기화 완료":"저장 완료 · 색인은 다음 질문에서 확인";
  if(saved.learning_synced!==false)notice("저장했습니다.");
}
function mergeExactEdits(base, changes){
  if(typeof base!=="string"||!Array.isArray(changes)||changes.length>20)throw Error("잘못된 병합 요청입니다.");
  const spans=changes.map(change=>{
    if(!change||typeof change.old!=="string"||typeof change.new!=="string"||!change.old.trim())throw Error("변경 형식 오류");
    const start=base.indexOf(change.old);
    if(start<0||base.indexOf(change.old,start+1)>=0)throw Error("수정 원문이 없거나 중복됩니다.");
    const end=start+change.old.length;
    if((start&&base[start-1]!=="\n")||(end<base.length&&base[end-1]!=="\n"&&base[end]!=="\n"))throw Error("수정 행 범위 오류");
    return {start,end,text:change.new};
  }).sort((a,b)=>a.start-b.start);
  let result="",last=0;
  for(const span of spans){
    if(span.start<last)throw Error("수정 범위가 겹칩니다.");
    result+=base.slice(last,span.start)+span.text;last=span.end;
  }
  return result+base.slice(last);
}
function mergeAtSpans(base, spans){
  if(typeof base!=="string"||!Array.isArray(spans)||!spans.length||spans.length>500)throw Error("잘못된 병합 요청입니다.");
  let result="",last=0;
  for(const span of [...spans].sort((a,b)=>a.start-b.start)){
    if(!Number.isSafeInteger(span.start)||!Number.isSafeInteger(span.end)||span.start<last||span.end<=span.start||span.end>base.length||
       typeof span.old!=="string"||typeof span.new!=="string"||base.slice(span.start,span.end)!==span.old)throw Error("원본 또는 수정 위치가 일치하지 않습니다.");
    result+=base.slice(last,span.start)+span.new;
    last=span.end;
  }
  return result+base.slice(last);
}
function mergeBuffer(payload){
  return payload.source_scope==="selection"?payload.editor_base:payload.code;
}
let googlePrevious = null;
function showGoogleOptions(){
  $("googleOptions").hidden=$("chatProvider").value!=="google";
  $("googleSendMode").textContent=$("googleConfirm").checked
    ?"미리보기 후 전송 · 채팅창에서 확인 필요"
    :"자동 검색 · Enter로 바로 전송";
}
$("chatProvider").addEventListener("change",showGoogleOptions);
$("googleConfirm").addEventListener("change",showGoogleOptions);
showGoogleOptions();
async function askGoogle(payload,task){
  function stage(label){
    if(chatWait!==task)return;
    task.title.textContent=label;
    $("teamStage").textContent=label;
  }
  const selected=payload.source_scope==="selection" && payload.focus?.toLowerCase().endsWith(".py");
  async function search(request,merge){
    const body={session:request.session,query:request.query};
    if(merge)Object.assign(body,{merge:true,path:payload.focus,base:payload.editor_base,
      old:payload.code,prefix:payload.editor_base?.slice(0,payload.selection?.from)});
    $("chatSend").textContent="검색 진행 중…";
    stage("Google 검색 준비 중 · 마스킹 완료");
    task.bubble.querySelector(".waitingDots").hidden=false;
    task.start=performance.now();
    task.elapsed.textContent="경과 0초";
    let polling=false, active=true;
    const timer=setInterval(async()=>{
      if(polling||chatWait!==task)return;
      polling=true;
      try{
        const state=await api("google-status",{session:request.session});
        if(active&&state.stage)stage(state.stage);
      }catch{if(active)stage("진행 상태 확인 실패 · 검색 결과 대기 중");}
      finally{polling=false;}
    },700);
    let data;
    try{ data=await api("google-answer",body); }
    finally{ active=false;clearInterval(timer); }
    googlePrevious={session:request.session,path:payload.focus,code:selected?payload.code:""};
    return data;
  }
  if(!$("googleConfirm").checked){
    const request=await api("google-preview",{question:payload.question,code:selected?payload.code:""});
    return search(request,selected && payload.merge_request);
  }
  const dialog=node("div");
  task.bubble.querySelector(".waitingDots").hidden=true;
  $("chatSend").textContent="미리보기 확인 중";
  stage("마스킹 미리보기 준비 중 · 전송 전");
  const follow=node("input");
  follow.type="checkbox";
  follow.disabled=!googlePrevious || googlePrevious.path!==payload.focus || googlePrevious.code!==payload.code;
  const followLabel=node("label");
  followLabel.append(follow,document.createTextNode(" 같은 코드에 이어서 질문"));
  const preview=node("textarea");
  preview.readOnly=true;
  preview.rows=7;
  preview.setAttribute("aria-label","Google에 전송할 문구");
  const review=node("input");
  review.type="checkbox";
  review.disabled=!selected || !payload.merge_request;
  const reviewLabel=node("label");
  reviewLabel.append(review,document.createTextNode(" 선택 줄에 적용할 수정안 검토"));
  const accept=node("button","Google AI 모드로 질문","solid");
  const cancel=node("button","닫기");
  accept.disabled=true;
  const status=node("p",selected
    ?"전송 문구를 확인하세요. 코드 구조와 공개 기술 이름은 검색어에 남을 수 있습니다. 사내 정보가 남아 있으면 닫고 질문을 수정하세요."
    :"전송 문구를 확인하세요. 전체 파일은 보내지 않습니다. 코드 구조가 질문에 남을 수 있습니다. 사내 정보가 남아 있으면 닫고 질문을 수정하세요.");
  const searchControls=node("div");
  searchControls.append(accept,cancel);
  dialog.append(node("h3","Google 검색으로 질문"),followLabel,preview,
    reviewLabel,searchControls,status);
  dialog.style.cssText="width:100%;min-width:0;overflow-wrap:anywhere";
  preview.style.cssText="width:100%;box-sizing:border-box";
  task.bubble.append(dialog);
  $("thread").scrollTop=$("thread").scrollHeight;
  let current, serial=0;
  async function refresh(){
    const id=++serial;
    current=null;
    accept.disabled=true;
    preview.value="";
    try{
      const data=await api("google-preview",{question:payload.question,
        code:selected?payload.code:"",session:follow.checked?googlePrevious?.session:undefined});
      if(id!==serial || !dialog.isConnected)return;
      stage("전송 전 · 아래 질문 버튼을 눌러 검색하세요");
      current=data;
      preview.value=data.query;
      if(data.warning)status.textContent=data.warning;
      accept.disabled=false;
    }catch(error){if(id===serial){stage("마스킹 실패 · 전송 안 됨");status.textContent=error.message;}}
  }
  const confirmed=await new Promise(resolve=>{
    cancel.onclick=()=>resolve(null);
    follow.onchange=refresh;
    accept.onclick=()=>{if(current)resolve(current);};
    refresh();
  });
  dialog.remove();
  return confirmed?search(confirmed,review.checked):null;
}
function checkedMerge(data,payload){
  const base=mergeBuffer(payload);
  if(data.target!==payload.focus||typeof base!=="string")throw Error("수정 대상이 일치하지 않습니다.");
  const spans=data.merge_spans;
  if(!Array.isArray(spans)||!spans.length)throw Error("검증된 변경 위치가 없습니다.");
  if(payload.source_scope==="selection"&&spans.some(span=>span.start<payload.selection.from||span.end>payload.selection.to))throw Error("선택 범위를 벗어났습니다.");
  const merged=mergeAtSpans(base,spans);
  if(!merged.trim()||merged===base)throw Error("유효한 변경 내용이 없습니다.");
  return {base,merged,target:data.target,spans,scope:payload.source_scope,selection:payload.selection,warnings:data.merge_warnings||[]};
}
function writeMergedBuffer(text, position){
  const view=$("codeview"),top=view.scrollTop,left=view.scrollLeft;
  view.value=text;
  const pos=Math.max(0,Math.min(position,text.length));
  view.setSelectionRange(pos,pos);
  view.dispatchEvent(new Event("input"));
  view.scrollTop=top;view.scrollLeft=left;syncCodeScroll();
  // A previously selected substring is invalid after a change.
  pendingSelection=null;
  if(pinned?.path===openPath)releasePin();
  clearAutoRowPrefix();
  if(!pinned&&["selection","indexed"].includes($("sourceScope").value))$("sourceScope").value="none";
  drawMentions();
}
function applyMergeProposal(msg){
  const p=msg.merge;
  if(!p||msg.applied)return;
  if(openPath!==p.target||!fileEditable||fileClipped||editorText()!==p.base){
    msg.manualCandidates=p.spans.map(item=>({old:item.old,new:item.new,language:"python"}));
    msg.manualBase=p.base||"";
    msg.proposal="";
    msg.errorInfo={code:604,title:"수정안 병합 보류",action:"merge",hint:"받은 수정 코드와 당시 원문을 복사해 직접 맞추세요. 자동 적용하지 않습니다."};
    msg.errorMessage="요청 당시 원문과 현재 편집 코드가 다릅니다.";
    msg.merge=null;msg.bubble=null;drawThread();
    return;
  }
  writeMergedBuffer(p.merged,p.spans[0].start);
  msg.applied=true;drawThread();
  notice("병합 완료 · 변경점 확인 후 Ctrl+S로 저장하세요.");
}
function undoMergeProposal(msg){
  const p=msg.merge;
  if(!p||!msg.applied)return;
  if(openPath!==p.target||!fileEditable||fileClipped||editorText()!==p.merged){
    notice("되돌리기 보류: 병합 이후 코드가 변경되었습니다.");return;
  }
  writeMergedBuffer(p.base,p.spans[0].start);
  msg.applied=false;drawThread();
  notice("병합 전 상태로 되돌렸습니다. 저장은 Ctrl+S입니다.");
}
async function applyChange(msg){
  if(msg.target && msg.target!==openPath&&!await openFile(msg.target))return;
  if(openPath!==msg.target||!fileEditable) return;
  if(msg.base!==undefined && msg.base!==editorText())return notice("편집 내용이 바뀌었습니다. 수정안을 다시 요청하세요.");
  if(pinned?.path===openPath)releasePin();
  $("codeview").value=msg.proposal;
  lineNumbers(msg.proposal);
  editorDirty=true;
  markTab();
  if(!msg.reviewOnly)await saveEditor();
  msg.applied=true;
  drawThread();
  notice(msg.reviewOnly?"편집기에 적용했습니다. Ctrl+S로 저장하세요.":"수정안을 적용하고 저장했습니다.");
}
$("codeview").addEventListener("input",()=>{
  if(pinned?.path===openPath&&pinned.text!==editorText()){
    releasePin();notice("원문이 변경되어 질문 고정을 해제했습니다.");
  }
  const changed=editorDirty;
  editorDirty=editorText()!==diskText;
  lineNumbers(editorText());
  if(changed!==editorDirty)markTab();
});
$("codeview").addEventListener("scroll",syncCodeScroll);
for(const event of ["click","keyup","select","focus"])$("codeview").addEventListener(event,updateEditorPosition);
$("codeview").addEventListener("compositionstart",()=>{syntaxComposing=true;scheduleSyntaxCheck(editorText());paintEditor(editorText());});
$("codeview").addEventListener("compositionend",()=>{syntaxComposing=false;lineNumbers(editorText());});
function jumpProblem(e){
  if(!e)return;
  const view=$("codeview");
  view.focus();
  view.setSelectionRange(e.start,e.end);
  const height=parseFloat(getComputedStyle(view).lineHeight)||20;
  view.scrollTop=Math.max(0,(e.line-3)*height);
  syncCodeScroll();updateEditorPosition();
}
$("editorDiagnostic").onclick=()=>{
  showIdeConsole("problems");
  const items=editorErrors(editorText());
  jumpProblem(items.find(item=>item.severity!=="warning")||items[0]);
};
let lastRun=null,runPoll=null,runStarting=false;
async function loadInterpreters(){
  const pick=$("interpreterPick");
  if(!pick)return;
  try{
    const data=await api("interpreters");
    const items=Array.isArray(data.items)?data.items:[];
    pick.replaceChildren(...items.map(item=>{
      const option=document.createElement("option");
      option.value=item.path;
      option.textContent=(item.version?item.version+" · ":"")+item.path;
      option.selected=item.path===data.selected;
      return option;
    }));
  }catch(error){notice(error.message);}
}
function showIdeConsole(tab){
  $("ideConsole").hidden=false;
  loadInterpreters();
  $("problemList").hidden=tab!=="problems";
  $("runOutput").hidden=tab!=="output";
  $("runLocations").hidden=tab!=="output"||!$("runLocations").childElementCount;
  $("showProblems").setAttribute("aria-pressed",String(tab==="problems"));
  $("showRunOutput").setAttribute("aria-pressed",String(tab==="output"));
  renderProblems();
}
function interpreterLabel(source){
  const env=source?.environment;
  if(!env||typeof env.version!=="string")return "Python: "+(source?.interpreter||"PyNote 실행 환경");
  const packs=Array.isArray(env.packages)?env.packages.map(item=>item.name+" "+(item.present?item.version:"없음")).join(", "):"";
  return ["Python "+env.version, env.path||source.interpreter, packs].filter(Boolean).join(" · ");
}
function renderProblems(){
  const panel=$("problemList");
  const current=editorDiagnostic?.path===openPath&&editorDiagnostic.text===editorText()?editorDiagnostic:null;
  panel.replaceChildren();
  $("ideInterpreter").textContent=interpreterLabel(current||lastRun);
  if(!current){panel.append(node("small","현재 파일 검사 대기 중"));return;}
  if(current.dependencyNote)panel.append(node("small",current.dependencyNote));
  if(!current.errors.length){panel.append(node("small",current.supported?"정적 검사 통과 · 실제 실행 결과는 별도 확인":"이 파일 형식은 정적 검사 대상이 아닙니다."));return;}
  for(const e of current.errors){
    const label=e.severity==="warning"?"경고":"확정 오류";
    const button=node("button",`${label} · ${e.line}행 ${e.column}열 · ${e.message}`,"ideProblem"+(e.severity==="warning"?" warn":""));
    button.type="button";button.title=e.detail||"";
    button.onclick=()=>{if(current.path===openPath&&current.text===editorText())jumpProblem(e);};
    panel.append(button);
  }
}
$("interpreterPick").onchange=async()=>{
  try{
    const data=await api("interpreter-select",{path:$("interpreterPick").value});
    editorDiagnostic=null;
    scheduleSyntaxCheck(editorText());
    $("ideInterpreter").textContent="Python: "+(data.selected||"");
  }catch(error){notice(error.message);loadInterpreters();}
};
$("showProblems").onclick=()=>showIdeConsole("problems");
$("checkProject").onclick=async()=>{
  showIdeConsole("problems");
  const panel=$("problemList");
  panel.replaceChildren(node("small","프로젝트 문법 검사 중"));
  try{
    const result=await api("project-syntax");
    const files=Array.isArray(result.files)?result.files:[];
    panel.replaceChildren();
    if(!files.length){
      panel.append(node("small","확정 문법 오류 없음 · 검사 "+(result.checked||0)+"개 · 실행 미검증"));
      return;
    }
    for(const file of files){
      for(const error of file.errors||[]){
        if(error.severity==="warning")continue;
        const button=node("button",`확정 오류 · ${file.path} · ${error.line}행 · ${error.message}`,"ideProblem");
        button.type="button";
        button.onclick=()=>{openFile(file.path).then(()=>jumpProblem(error)).catch(failure=>notice(failure.message));};
        panel.append(button);
      }
    }
    if(!panel.childElementCount)panel.append(node("small","확정 문법 오류 없음 · 검사 "+(result.checked||0)+"개 · 실행 미검증"));
  }catch(error){
    panel.replaceChildren(node("small",error.message||"프로젝트 검사 실패"));
  }
};
$("showRunOutput").onclick=()=>showIdeConsole("output");
$("openRunConsole").onclick=()=>showIdeConsole("output");
$("closeIdeConsole").onclick=()=>{$("ideConsole").hidden=true;};
$("checkCode").onclick=()=>{
  if(!openPath||!fileEditable||fileClipped)return notice("전체 편집 가능한 파일을 열어 주세요.");
  showIdeConsole("problems");
  editorDiagnostic=null;
  clearTimeout(diagnosticTimer);
  diagnosticPending={serial:++diagnosticSerial,path:openPath,text:editorText(),baseline:changeBaselines.get(openPath)??editorText()};
  diagnosticStatus("정적 검사 중");
  runSyntaxCheck();
};
function renderRun(data){
  if(!data?.active)return;
  lastRun=data;
  const extra=data.read_error?data.read_error:(data.truncated?"출력이 잘렸습니다":"");
  const failed=data.error_code===613;
  const exitText=data.running?"실행 중":data.reason||("종료 코드 "+(data.exit_code??"-"));
  const codeText=failed?"오류코드 613 · "+(data.error_title||"Python 실행 오류"):"";
  $("runState").textContent=[data.path||"",exitText,codeText,extra].filter(Boolean).join(" · ");
  $("runState").title=failed?(data.error_hint||""):"";
  $("ideInterpreter").textContent="Python: "+data.interpreter;
  const output=$("runOutput"),follow=output.scrollHeight-output.clientHeight-output.scrollTop<40;
  output.textContent=data.running?(data.output||"출력 대기 중"):(data.output||"");
  const places=$("runLocations");
  places.replaceChildren();
  for(const spot of Array.isArray(data.locations)?data.locations:[]){
    if(!spot||typeof spot.path!=="string"||!Number.isInteger(spot.line)||spot.line<1)continue;
    const button=node("button",spot.path+":"+spot.line,"runFrame");
    button.type="button";
    button.onclick=()=>openTrace(spot);
    places.append(button);
  }
  places.hidden=!places.childElementCount||output.hidden;
  if(follow)output.scrollTop=output.scrollHeight;
  $("stopPython").disabled=!data.running;
  $("runPython").disabled=!!data.running;
  $("askRunError").disabled=!!data.running||!String(data.output||"").trim();
}
async function openTrace(spot){
  if(!spot||typeof spot.path!=="string"||!Number.isInteger(spot.line)||spot.line<1)return;
  if(openPath!==spot.path&&!await openFile(spot.path))return;
  if(openPath!==spot.path)return;
  const lines=editorText().split("\n");
  if(spot.line>lines.length)return notice("그 행이 파일에 없습니다.");
  const start=lines.slice(0,spot.line-1).join("\n").length+(spot.line>1?1:0);
  const end=start+lines[spot.line-1].length;
  jumpProblem({line:spot.line,start,end});
}
async function pollRun(){
  clearTimeout(runPoll);
  try{const data=await api("run-status");if(!data.active)return;renderRun(data);if(data.running)runPoll=setTimeout(pollRun,750);}
  catch(error){notice(error.message);}
}
async function restoreRun(){
  try{
    const data=await api("run-status");
    if(!data.active)return;
    renderRun(data);
    if(data.running){showIdeConsole("output");pollRun();}
  }catch(error){notice(error.message);}
}
$("runPython").onclick=async()=>{
  if(runStarting)return;
  if(lastRun?.running&&lastRun.path===openPath)return notice("이 파일은 이미 실행 중입니다.");
  if(lastRun?.running)return notice("다른 실행 작업이 진행 중입니다.");
  if(!/\.py$/i.test(openPath)||!fileEditable||fileClipped)return notice("편집 가능한 Python 파일을 열어 주세요.");
  if(editorDirty)return notice("먼저 Ctrl+S로 저장한 뒤 실행하세요.");
  const path=openPath,revision=diskRevision;
  if(!confirm(path+" 파일을 실행하시겠습니까? 실제 파일 변경·외부 접속 등 코드의 동작이 수행될 수 있습니다."))return;
  runStarting=true;
  try{
    showIdeConsole("output");
    renderRun(await api("run-python",{path,revision,confirmed:true}));
    pollRun();
  }catch(error){notice(error.message);showIdeConsole("problems");}
  finally{runStarting=false;}
};
$("stopPython").onclick=async()=>{try{renderRun(await api("run-stop"));pollRun();}catch(error){notice(error.message);}};
function runLogQuestion(output, errorCode){
  const text=String(output??"");
  if(!text.trim())return null;
  const failed=errorCode===613||text.includes("Traceback (most recent call last)");
  return {log:text.slice(-24000), question:failed?"실행 결과의 오류 원인을 확인하고 필요한 부분만 수정해줘.":"실행 결과를 확인해줘."};
}
$("askRunError").onclick=async()=>{
  const ask=runLogQuestion(lastRun?.output, lastRun?.error_code);
  if(!ask||lastRun?.running)return;
  if(openPath!==lastRun.path&&!await openFile(lastRun.path))return;
  if(openPath!==lastRun.path)return;
  if(pinned)releasePin();
  clearAutoRowPrefix();pendingSelection=null;
  $("chatMode").value="ai";$("sourceScope").value="file";
  $("pyLog").value=ask.log;
  $("prompt").value=ask.question;
  drawMentions();$("prompt").focus();
};
if(typeof ResizeObserver!=="undefined")new ResizeObserver(syncCodeScroll).observe($("codeSurface"));
function indentationEdit(text,start,end,outdent=false){
  const selected=end>start;
  if(!selected&&!outdent)return {from:start,to:end,text:"    ",start:start+4,end:start+4};
  const first=start===0?0:text.lastIndexOf("\n",start-1)+1;
  const lastPos=selected&&text[end-1]==="\n"?end-1:end;
  const newline=text.indexOf("\n",lastPos);
  const last=newline===-1?text.length:newline;
  const lines=text.slice(first,last).split("\n");
  const edits=lines.map(line=>{
    if(!outdent)return {line:"    "+line,delta:4};
    const remove=line.match(/^(?: {1,4}|\t)/)?.[0].length||0;
    return {line:line.slice(remove),delta:-remove};
  });
  const result=edits.map(e=>e.line).join("\n");
  if(!selected){
    const caret=Math.max(first,start+edits[0].delta);
    return {from:first,to:last,text:result,start:caret,end:caret};
  }
  return {from:first,to:last,text:result,start:first,end:first+result.length};
}
$("codeview").addEventListener("keydown",event=>{
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==="s"){
    event.preventDefault();
    saveEditor().catch(error=>notice(error.message));
  }
  if(event.key==="Tab"&&!event.isComposing&&!event.ctrlKey&&!event.metaKey&&!event.altKey&&!$("codeview").readOnly){
    event.preventDefault();
    const view=$("codeview"),direction=view.selectionDirection;
    const edit=indentationEdit(view.value,view.selectionStart,view.selectionEnd,event.shiftKey);
    view.setRangeText(edit.text,edit.from,edit.to,"preserve");
    view.setSelectionRange(edit.start,edit.end,direction);
    view.dispatchEvent(new Event("input"));
  }
});
$("saveFile").onclick=()=>saveEditor().catch(error=>notice(error.message));
let sourceSyncBusy=false;
async function syncSourceIndex(project,folder=""){
  if(sourceSyncBusy)return;
  if(!project&&(!openPath||!fileEditable||fileClipped))return notice("편집 가능한 파일을 열어 주세요.");
  const path=openPath, revision=diskRevision, before=editorText();
  const wasDirty=editorDirty;
  const position=$("codeview").selectionStart, scroll=$("codeview").scrollTop;
  sourceSyncBusy=true;
  $("treeSync").disabled=$("folderSync").disabled=true;
  $("syncSourceFile").disabled=$("syncSourceProject").disabled=true;
  const status=$("sourceSyncStatus");
  $("treeStatus").textContent=status.textContent=project?"색인 동기화 중…":"파일 색인 동기화 중…";
  try{
    const tracked=[...new Set([...tabs,...mentions,...changeBaselines.keys()])].slice(0,100);
    const data=await api("source-index-sync",{...(project?{project:true,folder}:{path}),tracked});
    fileIndex=null;
    ++searchId;
    for(const id of ["findHits","paletteList","mentionBox"])$(id).replaceChildren();
    $("palette").hidden=$("mentionBox").hidden=true;
    const removed=new Set(data.deleted||[]);
    if(data.missing)removed.add(path);
    const keepDraft=removed.has(openPath)&&editorDirty;
    const savedDrafts=[...removed].filter(p=>p===openPath?keepDraft:tabStates.get(p)?.dirty);
    tabs=tabs.filter(p=>!removed.has(p)||tabStates.get(p)?.dirty||p===openPath&&keepDraft);
    for(const p of removed)if(!tabStates.get(p)?.dirty)tabStates.delete(p);
    if(pinned&&removed.has(pinned.path))releasePin();
    mentions=mentions.filter(p=>!removed.has(p));
    for(const p of removed)changeBaselines.delete(p);
    if(removed.has(openPath)&&!keepDraft){
      const previousFolder=selectedFolder;
      setEditor("","",false);
      selectFolder(previousFolder);
    }
    drawTabs();drawMentions();
    await loadTree(true);
    const summary=project||data.missing?
      "갱신 "+data.updated+"개 · 재사용 "+data.reused+"개 · 삭제 반영 "+data.removed+"개 · 제외 "+data.skipped+"개 · 문법 오류 "+data.syntax_errors+"개"+
      (data.persistent?"":" · DB 저장 오류")+(savedDrafts.length?" · 삭제된 원본의 미저장 편집본 유지 ("+savedDrafts.length+"개). 코드를 복사하세요.":""):"";
    status.textContent=summary;
    if(data.learning_synced===false)notice("학습 색인 갱신 실패. 다시 동기화하세요.");
    if(data.missing)return;
    let current=data;
    if(project){
      if(!path||openPath!==path||removed.has(path)||!fileEditable||folder&&!path.startsWith(folder+"/"))return;
      current=await api("view",{path,full:true});
      if(!current.editable||current.clipped)return;
    }
    const changed=current.revision!==revision;
    if(changed&&openPath===path&&diskRevision===revision&&editorText()===before&&!wasDirty&&!editorDirty){
      const scope=$("sourceScope").value;
      const folderBefore=selectedFolder;
      setEditor(path,current.code,false,current.revision,true);
      selectFolder(folderBefore);
      if(!pinned)$("sourceScope").value=scope==="selection"?"indexed":scope;
      pendingSelection=null;drawMentions();
      const view=$("codeview");
      view.setSelectionRange(Math.min(position,view.value.length),Math.min(position,view.value.length));
      view.scrollTop=scroll;syncCodeScroll();
    }
    const detail=data.text_only?"파일 확인":(data.reused?"색인 재사용":"색인 갱신")+
      (data.persistent?" · SQLite 저장":" · DB 오류: 메모리 색인")+(!data.parsed?" · 문법 오류: 행 기준":"");
    status.textContent=(summary||detail)+(changed?(openPath===path&&diskRevision===current.revision?" · 외부 변경 반영":" · 외부 변경 감지: 편집본 유지"):"")+
      (openPath===path&&editorDirty?" · 미저장 편집본 유지":"");
  }catch(error){status.textContent=error.message;notice(error.message);}
  finally{$("treeStatus").textContent=status.textContent;sourceSyncBusy=false;$("treeSync").disabled=false;$("folderSync").disabled=!selectedFolder;$("syncSourceFile").disabled=$("syncSourceProject").disabled=false;}
}
$("syncSourceFile").onclick=()=>syncSourceIndex(false);
$("syncSourceProject").onclick=()=>syncSourceIndex(true);
$("fixImports").onclick=()=>{
  const current=editorText(),fix=editorDiagnostic?.path===openPath&&editorDiagnostic.text===current?editorDiagnostic.fix:null;
  if(!fix||!fileEditable||fileClipped)return notice("현재 코드 검사를 먼저 완료하세요.");
  if(!Number.isInteger(fix.offset)||fix.offset<0||fix.offset>current.length)return notice("import 위치를 확인할 수 없습니다.");
  const view=$("codeview");
  view.setRangeText(fix.text,fix.offset,fix.offset,"end");
  view.dispatchEvent(new Event("input"));
  notice("로컬 import 추가: "+fix.imports.join(" · ")+" · Ctrl+S로 저장하세요.");
};
$("clearChangeMarks").onclick=()=>{
  if(!openPath||!fileEditable||fileClipped)return;
  rememberBaseline(openPath,editorText());
  editorDiagnostic=null;
  $("editdiff").hidden=true;$("editdiff").replaceChildren();
  lineNumbers(editorText());
  notice("현재 코드를 새 변경 추적 기준으로 설정했습니다.");
};
$("showDiff").onclick=async()=>{
  if(!openPath||!fileEditable)return;
  const panel=$("editdiff");
  if(!panel.hidden){panel.hidden=true;return;}
  const path=openPath,code=editorText(),baseline=changeBaselines.get(path)??diskText;
  const cached=editorDiagnostic?.path===path&&editorDiagnostic.text===code&&editorDiagnostic.baseline===baseline?editorDiagnostic:null;
  try{
    const data=cached||await api("syntax-check",{path,code,baseline});
    if(openPath!==path||editorText()!==code||changeBaselines.get(path)!==baseline)return;
    panel.replaceChildren(diffNode(data.diff,{target:path,after:true,expected:code}));
    panel.hidden=false;
  }catch(error){notice(error.message);}
};
let selectedFolder="";
const expandedPaths=new Set();
function selectFolder(path){
  selectedFolder=path;
  $("folderPath").textContent=path?path.split("/").join(" › "):"프로젝트";
  $("folderPath").title=path||$("projectName").textContent;
  $("folderSync").disabled=!path||sourceSyncBusy;
  for(const el of $("tree").querySelectorAll("[data-path]")){
    const name=el.dataset.path;
    el.classList.toggle("active",el.classList.contains("folder")?name===path:name===openPath);
    el.classList.toggle("ancestor",path.startsWith(name+"/"));
  }
}
$("folderHome").onclick=()=>selectFolder("");
$("folderSync").onclick=()=>{if(selectedFolder)syncSourceIndex(true,selectedFolder);};
$("treeSync").onclick=()=>syncSourceIndex(true);
async function revealPath(path){
  const parts=path.split("/");
  let box=$("tree");
  for(let i=0;i<parts.length;i++){
    const name=parts.slice(0,i+1).join("/");
    let button;
    while(!(button=Array.from(box.children).find(el=>el.dataset.path===name))){
      const more=box.querySelector(":scope > .treeMore");
      if(!more||more.disabled)return false;
      await more.onclick();
      if(more.isConnected)return false;
    }
    if(button.classList.contains("folder")){
      if(button.nextElementSibling.hidden)await button.expandFolder();
      box=button.nextElementSibling;
    }
    if(i===parts.length-1)button.scrollIntoView({block:"nearest"});
  }
  return true;
}
// Explorer context menu: capture the clicked folder, not the currently open file.
let folderMenu=null, folderMenuOrigin=null;
function closeFolderMenu(restore=false){
  if(!folderMenu)return;
  folderMenu.remove();folderMenu=null;
  if(restore&&folderMenuOrigin?.isConnected)folderMenuOrigin.focus({preventScroll:true});
  folderMenuOrigin=null;
}
function showFolderMenu(event,path,origin){
  event.preventDefault();event.stopPropagation();
  closeFolderMenu();
  folderMenuOrigin=origin;
  const menu=node("div","","folderContextMenu");
  menu.setAttribute("role","menu");
  menu.setAttribute("aria-label","폴더 메뉴");
  const open=node("button","Windows 탐색기에서 폴더 열기");
  open.type="button";open.setAttribute("role","menuitem");
  open.onclick=async()=>{
    closeFolderMenu(true);
    try{
      await api("open-folder",{path});
      notice("Windows 탐색기 열기 요청 완료");
    }catch(error){notice(error.message);}
  };
  menu.append(open);document.body.append(menu);folderMenu=menu;
  const rect=origin.getBoundingClientRect();
  const keyboard=event.type==="keydown"||(!event.clientX&&!event.clientY);
  const x=keyboard?rect.left: event.clientX;
  const y=keyboard?rect.bottom: event.clientY;
  menu.style.left=Math.max(4,Math.min(x,window.innerWidth-menu.offsetWidth-4))+"px";
  menu.style.top=Math.max(4,Math.min(y,window.innerHeight-menu.offsetHeight-4))+"px";
  open.focus({preventScroll:true});
}
function bindFolderMenu(button,path){
  button.addEventListener("contextmenu",event=>showFolderMenu(event,path,button));
  button.addEventListener("keydown",event=>{
    if(event.key==="ContextMenu"||(event.shiftKey&&event.key==="F10"))showFolderMenu(event,path,button);
  });
}
document.addEventListener("pointerdown",event=>{if(folderMenu&&!folderMenu.contains(event.target))closeFolderMenu();},true);
document.addEventListener("keydown",event=>{if(folderMenu&&event.key==="Escape"){event.preventDefault();event.stopPropagation();closeFolderMenu(true);}},true);
window.addEventListener("resize",()=>closeFolderMenu());
$("tree").addEventListener("scroll",()=>closeFolderMenu());
bindFolderMenu($("folderHome"),"");
function placeNode(parent, item){
  const button=node("button", "", item.kind==="dir"?"folder":"file");
  button.title=item.path;
  button.dataset.path=item.path;
  button.classList.toggle("active",item.kind==="dir"?item.path===selectedFolder:item.path===openPath);
  const twist=node("span", item.kind==="dir"?"▸":item.name.split(".").pop().slice(0,3).toUpperCase(), "twist");
  const pad=node("span","","pad d"+Math.min(item.depth,12));
  button.append(pad, twist, document.createTextNode(item.name));
  if(item.kind==="file"){
    button.dataset.path=item.path;
    button.draggable=/\.py$/i.test(item.path);
    button.addEventListener("dragstart",event=>{
      event.dataTransfer.setData("text/plain","@"+item.path);
      event.dataTransfer.setData("application/x-pynote",item.path);
      event.dataTransfer.effectAllowed="copy";
    });
    button.onclick=()=>openFile(item.path).catch(error=>notice(error.message));
  }else{
    bindFolderMenu(button,item.path);
    const box=node("div");
    box.hidden=true;
    button.setAttribute("aria-expanded","false");
    button.onclick=()=>{
      selectFolder(item.path);
      if(!box.hidden){
        box.hidden=true;
        button.setAttribute("aria-expanded","false");
        for(const name of expandedPaths){
          if(name===item.path||name.startsWith(item.path+"/"))expandedPaths.delete(name);
        }
        box.replaceChildren();
        twist.textContent="▸";
        return;
      }
      return button.expandFolder();
    };
    button.expandFolder=async()=>{
      expandedPaths.add(item.path);
      button.setAttribute("aria-expanded","true");
      twist.textContent="▾";
      box.hidden=false;
      try{
        const data=await api("browse",{path:item.path});
        if(box.hidden)return;
        box.replaceChildren();
        appendDirectory(box,data,item.path);
      }catch(error){box.replaceChildren(node("small",error.message));}
    };
    parent.append(button, box);
    return;
  }
  parent.append(button);
}
function appendDirectory(parent,data,path){
  const items=data.entries||[];
  if(!items.length&&!parent.children.length)parent.append(node("div","표시할 파일이 없습니다."));
  for(const entry of items){
    placeNode(parent,{name:entry.path.split("/").pop(),path:entry.path,kind:entry.kind,depth:entry.path.split("/").length-1});
  }
  if(data.truncated&&Number.isInteger(data.next_offset)){
    const more=node("button","더 보기 · 다음 300개","file treeMore");
    more.type="button";
    more.onclick=async()=>{
      more.disabled=true;
      try{
        const next=await api("browse",{path,offset:data.next_offset});
        if(!more.isConnected)return;
        more.remove();appendDirectory(parent,next,path);
      }catch(error){more.disabled=false;notice(error.message);}
    };
    parent.append(more);
  }
}
async function loadTree(restore=false){
  closeFolderMenu();
  const treeScroll=$("tree").scrollTop;
  const expanded=restore===true?[...expandedPaths]:[];
  const data=await api("browse",{path:""});
  $("projectName").textContent=data.root;
  const tree=$("tree");
  expandedPaths.clear();
  tree.replaceChildren();
  appendDirectory(tree,data,"");
  for(const name of expanded)await revealPath(name);
  if(selectedFolder)await revealPath(selectedFolder);
  if(selectedFolder&&![...tree.querySelectorAll(".folder")].some(el=>el.dataset.path===selectedFolder))selectFolder("");
  selectFolder(selectedFolder);
  tree.scrollTop=treeScroll;
}
function workspaceRule(){
  for(const sheet of document.styleSheets){
    let rules;
    try{ rules=sheet.cssRules; }catch{ continue; }
    for(const rule of rules) if(rule.selectorText==="#workspace") return rule;
  }
}
function setPane(name, width){
  const rule=workspaceRule();
  if(rule) rule.style.setProperty(name, Math.round(width)+"px");
}
function dragSplit(handle, edge){
  handle.addEventListener("pointerdown", event=>{
    if(event.button!==0) return;
    event.preventDefault();
    handle.classList.add("dragging");
    const startX=event.clientX;
    const tree=$("filetree").getBoundingClientRect().width;
    const chat=$("chatpane").getBoundingClientRect().width;
    const limit=$("workspace").getBoundingClientRect().width-400;
    function move(e){
      const dx=e.clientX-startX;
      if(edge==="tree") setPane("--tree-w", Math.min(Math.max(160, tree+dx), limit));
      else setPane("--chat-w", Math.min(Math.max(220, chat-dx), limit));
    }
    function up(){
      handle.classList.remove("dragging");
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      sessionStorage.setItem("pynote-tree-w", getComputedStyle($("workspace")).getPropertyValue("--tree-w").trim());
      sessionStorage.setItem("pynote-chat-w", getComputedStyle($("workspace")).getPropertyValue("--chat-w").trim());
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  });
  handle.addEventListener("dblclick", ()=>{
    setPane(edge==="tree"?"--tree-w":"--chat-w", edge==="tree"?268:360);
  });
}
const savedTree=Number.parseFloat(sessionStorage.getItem("pynote-tree-w")||"");
const savedChat=Number.parseFloat(sessionStorage.getItem("pynote-chat-w")||"");
if(savedTree) setPane("--tree-w", savedTree);
if(savedChat) setPane("--chat-w", savedChat);
dragSplit($("splitTree"), "tree");
dragSplit($("splitChat"), "chat");

/* Keep the user's chat layout for the current browser session. */
const chatResizeHandle=$("chatResize");
function chatHeightBounds(){
  const pane=$("chatpane").clientHeight;
  const title=$("chatpane").querySelector(".chat-title").offsetHeight;
  const available=pane-title-chatResizeHandle.offsetHeight-$("questionBar").offsetHeight-90;
  const max=Math.max(0,Math.min(available,pane-($("questionBar").hidden?150:178)));
  const minimum=112+["questionModes","questionScopeStatus","chatQuickBar","teamProgress"]
    .reduce((height,id)=>height+$(id).offsetHeight,0)+($("chatInputSettings").hidden?0:72);
  return {min:Math.min(minimum,max),max};
}
function syncChatHeightAria(){
  const {min,max}=chatHeightBounds();
  chatResizeHandle.setAttribute("aria-valuemin",String(Math.round(min)));
  chatResizeHandle.setAttribute("aria-valuemax",String(Math.round(max)));
  chatResizeHandle.setAttribute("aria-valuenow",String(Math.round($("composer").getBoundingClientRect().height)));
}
function setChatHeight(height, remember=true){
  const {min,max}=chatHeightBounds();
  const value=Math.round(Math.max(min,Math.min(max,height)));
  const rule=workspaceRule();
  if(rule)rule.style.setProperty("--composer-h",value+"px");
  if(remember)sessionStorage.setItem("pynote-chat-height",String(value));
  syncChatHeightAria();
}
function resetChatHeight(){
  const rule=workspaceRule();
  if(rule)rule.style.removeProperty("--composer-h");
  sessionStorage.removeItem("pynote-chat-height");
  syncChatHeightAria();
}
function toggleChatSection(buttonId,sectionId,open,persist=true){
  const button=$(buttonId), section=$(sectionId);
  section.hidden=!open;
  button.setAttribute("aria-expanded",String(open));
  if(sectionId==="chatExtras")button.textContent=open?"부가 옵션 ▴":"부가 옵션 ▾";
  else button.textContent=open?"고급 설정 닫기":"고급 설정";
  if(persist)sessionStorage.setItem("pynote-"+sectionId+(sectionId==="chatInputSettings"?"-v2":""),open?"1":"0");
  if(open&&persist&&sessionStorage.getItem("pynote-chat-height")){
    const current=$("composer").getBoundingClientRect().height;
    setChatHeight(Math.max(current,sectionId==="chatExtras"?360:240));
  }
  syncChatHeightAria();
}
toggleChatSection("chatSettingsToggle","chatInputSettings",sessionStorage.getItem("pynote-chatInputSettings-v2")==="1",false);
toggleChatSection("chatExtrasToggle","chatExtras",sessionStorage.getItem("pynote-chatExtras")==="1",false);
$("chatSettingsToggle").onclick=()=>toggleChatSection("chatSettingsToggle","chatInputSettings",$("chatInputSettings").hidden);
$("chatExtrasToggle").onclick=()=>toggleChatSection("chatExtrasToggle","chatExtras",$("chatExtras").hidden);
$("quickSample").onclick=()=>$("sampleFile").click();
$("quickModel").onclick=()=>toggleChatSection("chatSettingsToggle","chatInputSettings",$("chatInputSettings").hidden);
let modelTouched=false, modelInfo={};
function showActiveModel(info={}){
  if(info.model)modelInfo=info;
  const current=modelInfo;
  const el=$("activeModel");
  if(!el||!current.model)return;
  const picked=$("chatModel")?.value||"";
  const id=picked||current.model;
  const row=(current.catalog||[]).find(item=>item.id===id);
  const name=row?.name||(id===current.model?current.model_name:"")||id;
  const installed=row?!!row.installed:id===current.model?!!current.model_installed:false;
  el.textContent=(installed?"현재 모델 · ":"미설치 · ")+name;
  el.classList.toggle("missing",!installed);
  el.title=installed?"성능 설정에서 저장한 모델입니다. 다음 AI 요청에 사용됩니다.":"Model 폴더에 이 모델 파일이 없습니다.";
}
function updateQuickModel(){const select=$("manualModel").value?$("manualModel"):$("chatModel");$("quickModel").textContent=select.value?select.selectedOptions[0].textContent.split(" · ")[0]:"모델 자동";showActiveModel();}
$("chatModel").addEventListener("change",()=>{modelTouched=true;updateQuickModel();});
$("manualModel").addEventListener("change",updateQuickModel);
const savedChatHeight=Number.parseFloat(sessionStorage.getItem("pynote-chat-height")||"");
if(Number.isFinite(savedChatHeight))setChatHeight(savedChatHeight,false);
let chatDrag=null;
chatResizeHandle.addEventListener("pointerdown",event=>{
  if(event.button!==0)return;
  event.preventDefault();
  chatDrag={id:event.pointerId,y:event.clientY,height:$("composer").getBoundingClientRect().height};
  chatResizeHandle.setPointerCapture(event.pointerId);
  chatResizeHandle.classList.add("dragging");
});
chatResizeHandle.addEventListener("pointermove",event=>{
  if(!chatDrag||event.pointerId!==chatDrag.id)return;
  setChatHeight(chatDrag.height+chatDrag.y-event.clientY,false);
});
function endChatDrag(event){
  if(!chatDrag||event.pointerId!==chatDrag.id)return;
  chatDrag=null;
  chatResizeHandle.classList.remove("dragging");
  setChatHeight($("composer").getBoundingClientRect().height);
  if(chatResizeHandle.hasPointerCapture(event.pointerId))chatResizeHandle.releasePointerCapture(event.pointerId);
}
for(const type of ["pointerup","pointercancel","lostpointercapture"])chatResizeHandle.addEventListener(type,endChatDrag);
chatResizeHandle.addEventListener("dblclick",resetChatHeight);
chatResizeHandle.addEventListener("keydown",event=>{
  if(!["ArrowUp","ArrowDown","Home","End"].includes(event.key))return;
  event.preventDefault();
  const current=$("composer").getBoundingClientRect().height,{min,max}=chatHeightBounds();
  setChatHeight(event.key==="Home"?min:event.key==="End"?max:current+(event.key==="ArrowUp"?24:-24));
});
if(typeof ResizeObserver!=="undefined"){
  const chatObserver=new ResizeObserver(syncChatHeightAria);
  chatObserver.observe($("chatpane"));
  chatObserver.observe($("composer"));
}
window.addEventListener("resize",syncChatHeightAria);
syncChatHeightAria();

$("runDiag").onclick=async()=>{
  const data=await api("diagnose");
  agentMessages.push({role:"bot", text:data.text||"점검 완료"});
  drawThread();
  notice(data.ok?"점검 통과":"점검에서 확인할 항목이 있습니다.");
};
$("openLearn").onclick=()=>{$("legacy").hidden=false; view("learn");};
$("openStudio").onclick=()=>{$("legacy").hidden=false; view("studio");};
$("backAgent").onclick=()=>{$("legacy").hidden=true;$("prompt").focus({preventScroll:true});};
function mentionQuery(){
  const view=$("prompt");
  const before=view.value.slice(0, view.selectionStart);
  const match=before.match(/(^|\s)@([^\s@]*)$/);
  return match?match[2]:null;
}
async function showMentions(){
  const query=mentionQuery();
  const box=$("mentionBox");
  if(query===null){ box.hidden=true; box.replaceChildren(); return; }
  if(!fileIndex) fileIndex=(await api("files")).paths||[];
  if(mentionQuery()!==query)return;
  const needle=query.toLowerCase();
  const found=fileIndex.filter(path=>path.toLowerCase().includes(needle)).slice(0,20);
  box.replaceChildren(...found.map(path=>{
    const choice=node("button", path);
    choice.type="button";
    choice.onmousedown=event=>{
      event.preventDefault();
      const view=$("prompt");
      const before=view.value.slice(0, view.selectionStart).replace(/@([^\s@]*)$/,"");
      view.value=before+view.value.slice(view.selectionStart);
      addMention(path);
      box.hidden=true;
      view.focus();
    };
    return choice;
  }));
  box.hidden=!found.length;
}
let sampleText="", sampleName="", sampleVersion=0, reading=false;
function clearSample(){
  ++sampleVersion;
  sampleName=sampleText="";
  reading=false;
  $("sampleFile").value="";
  $("sampleUrl").value="";
  $("sampleState").textContent="";
}
async function readLocalText(file){
  const bytes=await file.arrayBuffer();
  let decoded;
  try{decoded=new TextDecoder("utf-8",{fatal:true}).decode(bytes);}
  catch{decoded=new TextDecoder("euc-kr",{fatal:true}).decode(bytes);}
  if(!decoded.trim()||decoded.includes("\0"))throw Error("빈 파일 또는 잘못된 형식입니다.");
  return decoded;
}
$("pyLogFile").onchange=async e=>{
  const file=e.target.files[0];
  e.target.value="";
  if(!file)return;
  if(reading)return notice("다른 첨부를 읽고 있습니다.");
  if(!/\.(log|txt)$/i.test(file.name))return notice("LOG 또는 TXT 파일을 선택하세요.");
  if($("pyLog").value.trim())return notice("기존 로그를 지운 뒤 첨부하세요.");
  const version=++sampleVersion;
  reading=true;
  try{
    const log=await readLocalText(file);
    if(version===sampleVersion&&!$("pyLog").value.trim())$("pyLog").value=log;
  }catch(error){if(version===sampleVersion)notice(error.message);}
  finally{if(version===sampleVersion)reading=false;}
};
$("fixLog").onclick=()=>{
  if(!$("pyLog").value.trim())return notice("오류 로그를 붙여넣거나 첨부하세요.");
  if(!$("prompt").value.trim()||$("prompt").value===autoRowPrefix)
    $("prompt").value=autoRowPrefix+"오류 원인과 해결 방법을 알려줘";
  $("composer").requestSubmit();
};
async function readSampleFile(file){
  if(!file)return;
  const version=++sampleVersion;
  reading=true;
  sampleText=sampleName="";
  $("sampleState").textContent="읽는 중";
  try{
    if(!/\.(txt|html?|json|xml|sql)$/i.test(file.name))throw Error("TXT, HTML, JSON, XML, SQL 파일을 선택하세요.");
    if(file.size>2_000_000)throw Error("첨부는 2MB 이하로 선택하세요.");
    const decoded=await readLocalText(file);
    if(version!==sampleVersion)return;
    sampleText=decoded;
    sampleName=file.name;
    $("sampleState").textContent=file.name+" · "+decoded.length+"자";
  }catch(err){if(version===sampleVersion){clearSample();notice(err.message);}}
  finally{if(version===sampleVersion)reading=false;}
}
$("sampleFile").onchange=()=>readSampleFile($("sampleFile").files[0]);
$("sampleClear").onclick=clearSample;
$("htmlExamples").onclick=event=>{
  const query=event.target.closest("button")?.dataset.query;
  if(!query)return;
  const input=$("prompt");
  if(input.value.trim()&&!input.value.trimStart().startsWith("<")&&!Array.from($("htmlExamples").querySelectorAll("button")).some(b=>b.dataset.query===input.value))
    return notice("작성 중인 질문을 유지했습니다. 질문을 비운 후 예시를 선택하세요.");
  input.value=input.value.trimStart().startsWith("<")?query+"\n"+input.value:query;
  input.focus();
};
$("speedTest").onclick=async()=>{
  const id=$("manualModel").value;
  if(!id)return notice("등록한 Gemma 4를 먼저 선택하세요.");
  if(!$("teamProgress").hidden||inlineBusy)return notice("진행 중인 작업을 먼저 종료하세요.");
  $("speedTest").disabled=true;
  $("teamProgress").hidden=false;
  $("teamStage").textContent="Gemma 속도 검사 중";
  $("speedResult").textContent="모델 로드 및 추론 중";
  try{
    const data=await api("engine-speed",{id});
    $("speedResult").textContent=id+" · 로드 "+data.load+"초 · 응답 "+data.seconds+"초 · "+(data.tokens_s?data.tokens_s.toFixed(2)+" tok/s":"토큰 속도 미제공")+" · 최대 RSS "+(data.peak?Math.round(data.peak/1048576)+" MiB":"미측정");
  }catch(err){$("speedResult").textContent=err.message;}
  finally{$("speedTest").disabled=false;$("teamProgress").hidden=true;}
};

$("prompt").addEventListener("input",()=>showMentions().catch(error=>notice(error.message)));
$("prompt").addEventListener("dragover",event=>{ event.preventDefault(); event.dataTransfer.dropEffect="copy"; });
$("prompt").addEventListener("drop",event=>{
  event.preventDefault();
  if(event.dataTransfer.files.length){readSampleFile(event.dataTransfer.files[0]);return;}
  const path=event.dataTransfer.getData("application/x-pynote")||(event.dataTransfer.getData("text/plain").match(/@(.+\.py)/)||[])[1];
  addMention(path);
});
$("teamStop").onclick=async()=>{
  const task=chatWait;
  if(task){
    if(task.stopping)return;
    task.stopping=true;
    task.title.textContent="중지 요청 중…";
    $("teamStop").disabled=true;
  }
  $("teamStage").textContent="중지 요청 중…";
  try{
    await api("engine-phi",{stop:true});
    if(task&&chatWait===task)$("teamStage").textContent="중지 처리 대기 중…";
  }catch(error){
    if(task&&chatWait===task){
      task.stopping=false;
      task.title.textContent="AI 응답 대기 중…";
      $("teamStop").disabled=false;
    }
    notice(error.message);
  }
};
let inlineBusy=false;
function newAgentChat(){
  if(!$("teamProgress").hidden||inlineBusy)return notice("진행 중인 작업이 끝나거나 중지된 후 새 채팅을 시작하세요.");
  releasePin();
  clearAutoRowPrefix();
  agentMessages=[];
  agentDraft=null;
  mentions=[];
  pendingSelection=null;
  pickJournal(null);
  clearSample();
  $("prompt").value="";
  $("pyLog").value="";
  $("pyLogFile").value="";
  $("manualModel").value="";
  $("chatMode").value="ai";
  $("codeIntent").value="auto";
  $("autoMerge").checked=false;
  $("sourceScope").value="none";
  updateQuickModel();
  $("speedResult").textContent="";
  $("agencyTag").value="";
  $("folderTag").value="";
  $("mentionBox").hidden=true;
  $("mentionBox").replaceChildren();
  $("composerOptions").querySelectorAll("details").forEach(detail=>detail.open=false);
  $("composerOptions").scrollTop=0;
  drawMentions();
  drawThread(true);
  $("legacy").hidden=true;
  $("prompt").focus({preventScroll:true});
}
$("agentNew").onclick=newAgentChat;
$("prompt").addEventListener("keydown",event=>{
  if(event.key==="Enter"&&!event.isComposing&&event.keyCode!==229&&(!event.shiftKey||event.ctrlKey||event.metaKey)){
    event.preventDefault();$("composer").requestSubmit();
  }
});
$("composer").onsubmit=async e=>{
  e.preventDefault();
  if(!$("teamProgress").hidden||inlineBusy)return notice("진행 중인 작업을 먼저 종료하세요.");
  if(reading)return notice("첨부를 읽고 있습니다.");
  if(pinned&&$("chatMode").value!=="ai")return notice("질문 고정을 해제한 뒤 내장 도구를 사용하세요.");
  if(pinned){
    const current=pinned.path===openPath?editorText():tabStates.get(pinned.path)?.text;
    if(current!==undefined&&pinned.text!==current)return notice("고정한 코드가 변경되었습니다. 원래 파일에서 다시 고정하세요.");
  }
  const ctx=pinned||editorContext();
  const sampleId=sampleVersion;
  const history=recentConversation();
  const mode=$("chatMode").value;
  const typedQuestion=$("prompt").value;
  const question=!typedQuestion.trim()&&!$("pyLog").value&&sampleText.trim()?(/^[\s\ufeff]*[\[{]/.test(sampleText)?"JSON 표본 구조와 파싱 방법을 알려줘":"첨부 표본의 구조와 파싱 방법을 알려줘"):typedQuestion;
  const url=$("sampleUrl").value.trim();
  const consoleText=$("pyLog").value;
  if(diagnosing)return notice("오류 진단 중입니다.");
  const localPattern=/^(?:_?csv\.Error|re\.error):|^진단|^\s*\d+\s*(?:라인|행|줄)\s*$|^\s*(?:오류|에러)\s*진단|ORA-\d{5}|SQLSTATE|ReadTimeout|ConnectTimeout|Traceback \(|File "[^"\n]+", line |\b\w+(?:Error|Exception|Warning)\b|\b(?:StopIteration|KeyboardInterrupt|SystemExit|gaierror|Timeout|BadZipFile)\b|(?:HTTP(?:\/\d\.\d)?\s*|status_?code["']?\s*[:=]\s*["']?)[45]\d\d|[45]\d\d\s*(?:오류|에러|Client Error|Server Error)|\.py\s*[:,]?\s*\d+|\d+\s*(?:라인|행|줄)\s*(?:오류|에러)|WinError \d+|Errno \d+/i;
  const incidentPattern=/파일.{0,16}(?:안\s*받|못\s*받|없음|미수신|미입수|누락|안\s*내려|안\s*됨)|(?:입수|다운로드|파싱|통신|네트워크)\s*(?:오류|에러|실패|중단|미완료|안\s*됨|안\s*돼)|(?:엘리먼트|요소|클릭|버튼).{0,18}(?:실패|오류|안\s*됨|안\s*돼|안\s*눌|못\s*찾|없음)|\.crdownload\b|빈\s*(파일|응답)|(?<![\d.])0\s*(바이트|bytes?\b)|no such element|read timed out|no tables found|unable to locate element|element click intercepted|CERTIFICATE_VERIFY_FAILED/i;
  const useGoogle=mode==="ai"&&$("chatProvider").value==="google";
  const namedError=question.split(/[\s.:]+/,12).some(word=>diagnosticNames.has(word));
  const explicitTask=/(?:파싱|변환|예제|코드).{0,12}(작성|생성|만들어)/.test(question)&&!/Traceback \(|File "[^"\n]+", line /.test(question);
  if((!useGoogle||consoleText.trim()||/Traceback \(|File ".+", line \d+/.test(question))&&!/^\s*AI\s*:/i.test(question)&&(consoleText.trim()||(!sampleText&&!url&&!explicitTask&&(namedError||localPattern.test(question)||incidentPattern.test(question))))){
    diagnosing=true;
    try{await localDiagnosis(ctx,question,consoleText);}
    catch(err){notice(err.message);}
    finally{diagnosing=false;}
    return;
  }
  const selection=pinned?.selection||pendingSelection;
  const autoRows=!!autoRowPrefix&&question.startsWith(autoRowPrefix)&&autoRowPath===ctx.path&&selection?.path===ctx.path;
  if(autoRows&&ctx.text.slice(selection.from,selection.to)!==selection.text)return notice("오류코드 604 · 선택한 코드가 변경되었습니다. 다시 드래그해 주세요.");
  if(sampleText&&consoleText)return notice("화면 첨부와 실행 로그는 별도로 보내세요.");
  const pasted=!!consoleText || !sampleText && /Traceback \(most recent call last\)|File ".+", line \d+|^.*(?:Error|Exception):/m.test(question);
  if((pasted||sampleText&&/수정|변경|고쳐/.test(question))&&ctx.clipped)return notice("파일이 일부만 열려 있습니다. 전체 소스를 열어 주세요.");
  if(consoleText&&(!/\.py$/i.test(ctx.path)||!ctx.editable))return notice("수정할 Python 파일을 먼저 열어 주세요.");
  const typed=sampleText||question.includes("<")?[]:[...question.matchAll(/@([^\s@]+\.py)/g)].map(match=>match[1]);
  let files=[...new Set([...mentions, ...typed])].slice(0,3);
  let scope=mode==="ai"?$("sourceScope").value:"file";
  const canRead=!!ctx.path&&ctx.editable&&!ctx.clipped;
  const pythonFocus=/\.py$/i.test(ctx.path)&&canRead?ctx.path:"";
  // Numeric row requests are explicit references, not ordinary chat.
  const rowRequest=/(?:^|[^\w.])\d{1,7}\s*(?:(?:행|라인|줄)?\s*(?:~|–|—|-|부터)\s*\d{1,7}\s*)?(?:행|라인|줄)|(?:라인|행|줄|lines?\b)\s*\d{1,7}|^\s*\d{1,7}(?:\s*(?:~|–|—|-)\s*\d{1,7})?(?=\s*(?:$|수정|변경|고쳐|설명|분석|검토|추가|삭제|개선|:))/i.test(question);
  if(mode==="ai"&&autoRows){
    scope="selection";
  }else if(mode==="ai"&&rowRequest&&!sampleText&&!(pasted&&scope==="selection"&&
      (ctx.selection||selection)&&!/\d+\s*(?:행|라인|줄)/.test(question.split("Traceback (")[0]))){
    if(!pythonFocus)return notice("행 번호로 질문할 Python 파일을 먼저 열어 주세요.");
    // The typed row overrides stale selection or full-file mode.
    scope="indexed";
    pendingSelection=null;
  }
  // Explicit references only. Merely opening an editor never attaches the file.
  if(mode==="ai"&&scope==="none"&&canRead&&!files.length&&
      /이\s*(코드|파일|함수)|현재\s*(코드|파일)|열린\s*(코드|파일)/.test(question)){
    scope=pythonFocus?"indexed":"file";
  }
  if(mode==="ai"&&scope==="selection"){
    const picked=(autoRows?selection:null)||ctx.selection|| (selection&&selection.path===ctx.path&&ctx.text.slice(selection.from,selection.to)===selection.text?selection:null);
    if(!canRead||!picked||!picked.text.trim())return notice("코드를 드래그하거나 질문창에 라인 번호를 입력하세요.");
    pendingSelection=picked;
    // A selection replaces a full attachment of the same file.
    files=files.filter(path=>path!==ctx.path);
  }
  if(mode==="ai"&&scope==="file"&&!canRead&&!consoleText)return notice("먼저 전체 텍스트 파일을 열어 주세요.");
  if(mode==="ai"&&scope==="indexed"&&!pythonFocus)return notice("빠른 코드 검색은 전체 Python 파일을 열어 주세요.");
  if(!question.trim()&&!files.length&&!consoleText&&!(mode==="ai"&&scope!=="none"))
    return notice("작성하거나 수정할 내용을 입력하세요.");
  const chosen=mode==="ai"&&scope==="indexed"?null:mode==="ai"&&scope==="selection"?pendingSelection:selection;
  const range=chosen?(autoRows?"["+chosen.path+"] ":chosen.path+" "+chosen.start+"–"+chosen.end+"행 "):"";
  const cursorLine=ctx.text.slice(0,ctx.cursor).split("\n").length;
  const scopeName=mode==="ai"&&scope==="indexed"?"["+ctx.path+(rowRequest?" 지정 행 검색":" 빠른 검색 · 커서 "+cursorLine+"행")+"] ":mode==="ai"&&scope==="file"?"["+ctx.path+" 전체] ":range;
  const shown=(sampleName?"["+sampleName+"] ":"")+scopeName+(files.map(path=>"@"+path).join(" ")+" "+question).trim();
  const payload={...journalTags(),journal_id:journalId, chat_mode:mode, auto_roles:$("autoRoles").checked,draft:agentDraft,
    question:question.trim()||(scope==="selection"?"선택한 코드를 설명해 주세요.":"이 파일을 설명해 주세요."), mentions:files, focus:mode==="ai"?"":pythonFocus};
  if(mode==="ai"){
    payload.conversation=history;
    payload.chat_style=$("chatStyle").value;
    payload.chat_model=$("chatModel").value;
    payload.request_id=crypto.randomUUID?crypto.randomUUID():Date.now()+"-"+Math.random().toString(36).slice(2);
    payload.source_scope=scope;
    payload.auto_related=$("autoRelated").checked;
    payload.code_intent=scope==="none"||scope==="selection"&&$("codeIntent").value==="explain"?"explain":"auto";
    payload.merge_request=payload.code_intent!=="explain"&&!/(?:설명만|분석만|검토만|수정하지\s*말|변경하지\s*말)/.test(question);
    if(scope==="selection"&&chosen){
      payload.focus=chosen.path;
      payload.code=chosen.text;
      payload.selection={start:chosen.start,end:chosen.end,from:chosen.from,to:chosen.to};
      payload.editor_base=ctx.text;
    }else if(scope==="indexed"&&pythonFocus){
      payload.focus=pythonFocus;
      payload.code=ctx.text; // local server only; the AI receives retrieved source ranges
      payload.cursor_line=cursorLine;
      if(ctx.revision)payload.source_revision=ctx.revision;
    }else if(scope==="file"&&canRead){
      payload.focus=ctx.path;
      payload.code=ctx.text;
    }else if(pythonFocus&&files.includes(pythonFocus)){
      payload.focus=pythonFocus;
      payload.code=ctx.text;
    }
  }else if(pythonFocus&&(files.includes(pythonFocus)||!files.length))payload.code=ctx.text;
  if(sampleText)payload.sample=sampleText;
  if(url)payload.question=url+"\n"+payload.question;
  if($("manualModel").value)payload.manual_model=$("manualModel").value;
  agentMessages.push({role:"user", text:consoleText?"[PyCharm 로그] "+shown:pasted?"[오류 로그 검토 요청]":shown});
  $("prompt").value="";
  autoRowPrefix="";autoRowPath="";
  mentions=[];
  // Keep the explicit scope for follow-up questions on the same open file.
  pendingSelection=mode==="ai"&&scope==="selection"?chosen:null;
  $("sourceScope").value=mode==="ai"?scope:"none";
  drawMentions();
  $("mentionBox").hidden=true;
  drawThread(true);
  $("prompt").focus({preventScroll:true});
  if(pasted){
    if(mode!=="ai")payload.selection=selection;
    payload.clipped=ctx.clipped;
    if(consoleText&&mode==="ai"&&["selection","indexed","file"].includes(payload.source_scope)){
      payload.question += "\n\n참고 실행 오류 로그 (데이터):\n"+consoleText;
    }else if(consoleText){
      payload.console=consoleText;
      payload.focus=pythonFocus;
      payload.question=question;
      payload.code=ctx.text;
    }
  }
  const savedIndexed=payload.source_scope==="indexed"&&!!payload.source_revision&&payload.code===ctx.saved&&!consoleText;
  let data;
  answeringPath=payload.focus;questionBar();drawTabs();updateQuestionModes();
  const waiting=useGoogle?beginChatWait("질문 마스킹 중 · Google 전송 전",false,"",false):beginChatWait(mode==="ai"?"AI 답변 생성 중…":"요청 처리 중…",true,payload.request_id||"");
  try{
    const outbound={...payload};
    if(payload.focus===ctx.path&&ctx.revision&&["file","selection"].includes(payload.source_scope))
      outbound.editor_revision=ctx.revision;
    if(savedIndexed)delete outbound.code;
    data=useGoogle?await askGoogle({...payload,question:question.trim()||"선택한 코드를 설명해 주세요."},waiting):await api("ask", outbound);
    if(!data){
      if(useGoogle&&agentMessages.at(-1)?.role==="user")agentMessages.pop();
      drawThread();
      if(!$("prompt").value)$("prompt").value=question;
      return;
    }
    if(Array.isArray(data.merge_changes)&&data.merge_changes.length){
      try{
        const request=payload.source_scope==="indexed"?{...payload,source_scope:"selection",editor_base:payload.code,selection:data.indexed_selection}:payload;
        if(payload.source_scope==="indexed"&&(!Number.isSafeInteger(request.selection?.from)||!Number.isSafeInteger(request.selection?.to)||request.selection.from<0||request.selection.to<=request.selection.from||request.selection.to>payload.code.length))throw Error("검색 구간 검증 실패");
        data.checkedMerge=checkedMerge(data,request);
      }
      catch(error){
        data.manual_candidates=(data.merge_changes||[]).map(item=>({...item,language:"python"}));
        data.manual_base=payload.editor_base||payload.code||"";
        data.proposal="";
        data.checkedMerge=undefined;
        data.error_info={code:604,title:"수정안 병합 보류",action:"merge",hint:"받은 수정 코드와 당시 원문을 복사해 직접 맞추세요. 자동 적용하지 않습니다."};
        data.error_message=error.message;
        data.text=(data.text||"")+"\n병합 보류";
      }
    }
    if(!useGoogle&&payload.manual_model===$("manualModel").value)$("manualModel").value="";
    updateQuickModel();
    if((sampleText||url)&&data.example&&sampleId===sampleVersion&&url===$("sampleUrl").value.trim())clearSample();
    if(payload.journal_id&&journalId===payload.journal_id)pickJournal(null);
    if(data.journal_status&&mode!=="ai")data.text=(data.text||"")+"\n"+data.journal_status;
  }
  catch(error){
    if(useGoogle && error.message.includes("자동 요청") && $("chatProvider").value==="google"){
      $("chatProvider").value="local";
      showGoogleOptions();
      error.message+=" 로컬 AI로 전환했습니다. 자동 재전송하지 않았습니다.";
    }
    if(!$("prompt").value)$("prompt").value=question;
    data={text:useGoogle?"Google 검색 중단 · "+error.message:"요청을 완료하지 못했습니다.",error_info:error.info||{code:699,title:"처리 오류",action:"ask"},error_message:error.message};}
  finally{
    if(waiting)finishChatWait(waiting);
    else{answeringPath=null;questionBar();drawTabs();updateQuestionModes();}
  }
  if(data.proposal&&payload.focus&&data.target!==payload.focus){
    data.proposal="";data.text=(data.text||"")+"\n적용 보류 · 질문 파일과 수정 대상이 다릅니다.";
  }
  if(data.proposal&&consoleText===$("pyLog").value)$("pyLog").value="";
  if(pasted&&!data.proposal&&!data.network_review&&!$("prompt").value)$("prompt").value=question;
  if(data.draft) agentDraft=data.draft;
  const bot={role:"bot",manualCandidates:data.manual_candidates||[],manualBase:data.manual_base||(data.manual_candidates?.length?(payload.editor_base||payload.code||""):""),errorInfo:data.error_info||data.metrics?.error_info,errorMessage:data.error_message||"",guideImages:data.guide_images,guideQuestions:data.guide_questions,origin:payload.focus, ai:data.answer_mode==="ai", model:data.model, metrics:data.metrics, sourceStatus:data.source_status, journalStatus:mode==="ai"?data.journal_status:"", language:data.language, text:data.text||"응답이 없습니다.", example:data.example||"", files:data.files, diff:data.diff||"", proposal:data.proposal||"", target:data.target||"", base:data.proposal&&data.target===payload.focus?payload.code:undefined, reviewOnly:pasted||data.review_only, applied:false, merge:data.checkedMerge};
  agentMessages.push(bot);
  drawThread();
  // Both partial and full edits always require explicit review and apply.
};
$("paletteForm").onsubmit=event=>{
  event.preventDefault();
  const first=$("paletteList").querySelector("button");
  if(!first) return;
  $("palette").hidden=true;
  openFile(first.textContent).catch(error=>notice(error.message));
};
$("paletteInput").addEventListener("input",()=>renderPalette($("paletteInput").value));
$("palette").addEventListener("mousedown",event=>{ if(event.target===$("palette")) $("palette").hidden=true; });
$("findNext").onclick=()=>{showFinder(false);findInFile();};
$("findInput").addEventListener("keydown",event=>{ if(event.key==="Enter"){ event.preventDefault(); if(globalFind)findInProject().catch(e=>notice(e.message));else findInFile(); } });
$("findProject").onclick=()=>findInProject().catch(error=>notice(error.message));
$("inlineEdit").onsubmit=async event=>{
  event.preventDefault();
  const question=$("inlinePrompt").value.trim();
  if(!question||!openPath) return;
  if(!/\.py$/i.test(openPath)||!fileEditable)return notice("AI 코드 수정은 편집 가능한 Python 파일에서 사용하세요.");
  if(inlineBusy||!$("teamProgress").hidden)return notice("진행 중인 작업을 먼저 종료하세요.");
  inlineBusy=true;
  $("inlineEdit").hidden=true;
  const picked=selectedLines();
  agentMessages.push({role:"user", text:(picked?`${picked.start}–${picked.end}행 `:"")+question});
  const origin=openPath,base=editorText();
  answeringPath=origin;questionBar();drawTabs();
  const waiting=beginChatWait("코드 수정안 생성 중…",false);
  try{
  const data=await api("ask",{...journalTags(),question, mentions:[openPath], focus:openPath, code:fileClipped?"":editorText()});
  if(data.target&&data.target!==origin)throw Error("질문 파일과 수정 대상이 다릅니다.");
  agentMessages.push({role:"bot", language:data.language, text:data.text||"응답이 없습니다.", example:data.example||"", files:data.files, diff:data.diff||"", proposal:data.proposal||"", target:origin,origin,base, applied:false});
  if(data.diff&&origin===openPath){ $("editdiff").replaceChildren(diffNode(data.diff)); $("editdiff").hidden=false; }
  drawThread();
  }catch(error){notice(error.message);}
  finally{finishChatWait(waiting);inlineBusy=false;}
};
$("inlineClose").onclick=()=>{$("inlineEdit").hidden=true;};
window.addEventListener("keydown",event=>{
  if(!$("legacy").hidden) return;
  const key=event.key.toLowerCase();
  if(event.key==="Escape"){
    $("palette").hidden=true;
    $("finder").hidden=true;
    $("inlineEdit").hidden=true;
    return;
  }
  if(!(event.ctrlKey||event.metaKey)) return;
  if(key==="p"){ event.preventDefault(); openPalette().catch(error=>notice(error.message)); }
  else if(key==="l"){ event.preventDefault(); focusChat(); }
  else if(key==="k"){ event.preventDefault(); $("inlineEdit").hidden=false; $("inlinePrompt").focus(); }
  else if(key==="f"&&event.shiftKey){ event.preventDefault(); showFinder(true); }
  else if(key==="f"){ event.preventDefault(); showFinder(); }
});
newChat();
newAgentChat();
lineNumbers(editorText());
refresh().then(()=>loadTree(true)).catch(()=>{$("state").textContent="연결 실패";notice("Python 서버 상태를 확인하세요.");});
restoreRun();

let kvSerial=0, kvRunning=false, kvEnvironment=null;
function displayKv(data){
  const report=$("kvReport");
  report.replaceChildren();
  for(const r of data.results||[]){
    const line=node("div","");
    const seconds=v=>Number.isFinite(v)?v.toFixed(2)+"초":"미측정";
    const speed=Number.isFinite(r.speed)?r.speed.toFixed(2)+" tok/s":"속도 미측정";
    const peak=r.peak?Math.round(r.peak/1048576)+" MiB":"미측정";
    line.append(node("strong",r.flash+" / "+r.cache+" · "+(r.correct?"예제 일치":"예제 불일치")));
    line.append(node("p","최대 앱 RSS "+peak+" · 전체 "+seconds(r.seconds)+" · 로딩 "+seconds(r.load)+" · 첫 출력 "+seconds(r.first)+" · "+speed+" · 스레드 "+r.threads+" · 컨텍스트 "+r.context));
    line.append(node("small",r.status));
    report.append(line);
  }
  if(data.advice)report.prepend(node("p",data.advice));
}
function kvBusy(value){
  for(const id of ["kvSave","kvAuto","kvModel","kvRun","kvFlash","kvType","kvCmd"])$(id).disabled=value;
  if(!value)$("kvType").disabled=$("kvFlash").value==="off";
}
async function readKv(save=false, automatic=false){
  const serial=++kvSerial, model=$("kvModel").value;
  kvBusy(true);
  $("kvStatus").textContent="확인 중…";
  try{
    const data=await api("engine-kv",{model,...(automatic?{automatic:true}:save?{flash:$("kvFlash").value,cache:$("kvType").value}:{})});
    if(serial!==kvSerial)return;
    $("kvModel").replaceChildren(...data.models.map(id=>new Option(id,id)));
    $("kvModel").value=model;
    $("kvFlash").value=data.flash;
    $("kvType").value=data.cache;
    $("kvStatus").textContent=(save?"저장 완료 · ":"")+(data.automatic?"모델별 자동 설정 · ":"")+(data.ollama?"Ollama · ":"GGUF 최근 시작 · ")+data.status;
    kvEnvironment=data.env;
    $("kvCmd").hidden=!data.ollama;
    $("kvRun").hidden=data.ollama;
    $("kvHelp").textContent=data.ollama?"서버 전체 설정입니다. 저장 후 시작 파일을 받아 기존 Ollama를 종료하고 파일을 실행하세요. Windows 전역 설정은 유지됩니다.":"이 모델 설정 저장을 누르면 다음 실행부터 반영됩니다. ?는 미확인입니다. 비교 시 설치한 모델을 세 번 순차 로드합니다. Linux 자동 설정은 검증된 비교 결과를 다음 로드부터 사용합니다.";
    displayKv(data);
  }catch(e){$("kvStatus").textContent=e.message;}
  finally{if(serial===kvSerial)kvBusy(false);}
}
$("kvPanel").ontoggle=()=>{if($("kvPanel").open&&!kvRunning)readKv();};
$("kvModel").onchange=()=>readKv();
$("kvFlash").onchange=$("kvType").onchange=()=>{
  if($("kvFlash").value==="off")$("kvType").value="f16";
  $("kvType").disabled=$("kvFlash").value==="off";
  $("kvCmd").disabled=true;
  $("kvStatus").textContent="변경 중 · 이 모델 설정 저장을 누르세요.";
};
$("kvSave").onclick=()=>readKv(true);
$("kvAuto").onclick=()=>readKv(false,true);
$("kvCmd").onclick=()=>{
  const lines=["@echo off","setlocal",...Object.entries(kvEnvironment).map(([key,value])=>'set "'+key+'='+value+'"'),"ollama serve","if errorlevel 1 pause","endlocal",""];
  downloadFile("pynote_ollama.cmd",lines.join("\r\n"),"text/plain");
};
$("kvRun").onclick=async()=>{
  if(kvRunning)return;
  kvRunning=true;kvBusy(true);$("kvStop").hidden=false;
  $("kvStatus").textContent="FP16 두 조건과 Q8_0을 순차 검사 중…";
  try{
    const data=await api("engine-kv-test",{model:$("kvModel").value});
    displayKv(data);
    $("kvStatus").textContent="비교 완료 · 생성 코드는 실행하지 않았습니다.";
  }catch(e){$("kvStatus").textContent=e.message;}
  finally{kvRunning=false;kvBusy(false);$("kvStop").hidden=true;}
};
$("kvStop").onclick=()=>api("engine-kv-stop").catch(e=>notice(e.message));

const perfLabels={
  threads:["추론 스레드 상한","개"],start:["CPU 시작 보류 기준","%"],
  stop:["CPU 중지 기준","%"],seconds:["고부하 지속 시간","초"],
  reserve:["최소 여유 메모리"," GiB"],limit:["앱 메모리 중지 기준"," GiB"],
  context:["컨텍스트"," 토큰"]
};
$("modelDownloads").onclick=()=>window.open(webPrefix+"/model-download.html","_blank","noopener,noreferrer");
$("perfOpen").onclick=$("perfStudio").onclick=async()=>{
  const data=await api("engine-performance");
  const gib=value=>Number.isFinite(value)?(value/1073741824).toFixed(2)+" GiB":"미측정";
  $("perfStats").textContent="현재 여유 "+gib(data.ram.available)+" · 앱 사용 "+gib(data.ram.rss)+" · 추론 중 앱 최대 "+gib(data.peak)+" · Windows 커밋 여유 "+gib(data.ram.commit_available);
  $("perfFields").replaceChildren();
  for(const [key,[label,unit]] of Object.entries(perfLabels)){
    const field=node("label",label), select=document.createElement("select");
    select.name=key;
    for(const n of [...data.options[key]].sort((a,b)=>a-b))select.add(new Option(n===0&&["start","stop","limit"].includes(key)?"해제":n+unit,n));
    select.value=data.values[key];
    field.append(select);
    $("perfFields").append(field);
  }
  $("perfError").textContent=data.warning;
  const catalog=data.catalog||[];
  modelInfo=data;
  $("perfModel").replaceChildren(...catalog.map(item=>{
    const option=new Option((item.installed?"":"미설치 · ")+item.name,item.id);
    option.disabled=!item.installed;
    return option;
  }));
  if([...$("perfModel").options].some(option=>option.value===data.model))$("perfModel").value=data.model;
  const markChosen=()=>{
    const id=$("perfModel").value;
    for(const row of $("perfModels").children)row.classList.toggle("chosen",row.dataset.id===id);
  };
  $("perfModels").replaceChildren(...catalog.map(item=>{
    const row=document.createElement("li");
    row.dataset.id=item.id;
    row.className=item.installed?"installed":"missing";
    row.append(node("strong",item.installed?"설치됨":"미설치"),node("span",item.name),node("small",item.in_settings?"성능 설정":"추가 다운로드"));
    if(item.download_url){
      const link=node("a",item.installed?"다시 다운로드":"직접 다운로드");
      link.href=item.download_url;
      link.target="_blank";
      link.rel="noopener noreferrer";
      link.title=item.filename+" · Model 폴더에 저장";
      link.setAttribute("aria-label",item.name+" "+link.textContent);
      link.onclick=event=>{
        event.stopPropagation();
        $("perfError").textContent=item.filename+" 파일을 Model 폴더에 저장한 뒤 성능 설정을 다시 열어 주세요.";
      };
      row.lastElementChild.replaceChildren(link);
    }
    row.onclick=()=>{
      if(!item.installed){$("perfError").textContent=item.name+" 파일이 없습니다. 모델 다운로드에서 받은 뒤 저장하세요.";return;}
      $("perfModel").value=item.id;
      $("perfError").textContent="저장하면 "+item.name+"이 다음 질문에 사용됩니다.";
      markChosen();
    };
    return row;
  }));
  markChosen();
  $("perfModel").onchange=markChosen;
  $("perfModelGuide").textContent=catalog.some(item=>!item.in_settings)
    ?"성능 설정에 없는 모델은 상단 모델 다운로드에서 추가로 받습니다. 설치됨과 미설치는 Model 폴더의 파일 크기로 구분합니다."
    :"설치됨과 미설치는 Model 폴더의 파일 크기로 구분합니다.";
  $("perfFocus").onclick=()=>{
    const gib=1073741824;
    const free=data.ram.available||0,total=data.ram.total||0;
    const cpu=navigator.hardwareConcurrency||2;
    const enough=free>=8*gib&&total>=12*gib;
    const values={...data.values,threads:cpu>=8?4:cpu>=4?2:1,start:0,stop:0,seconds:8,
      context:enough?8192:4096,limit:0,reserve:Math.max(2.5,data.values.reserve)};
    for(const [key,value] of Object.entries(values))$("perfForm").elements.namedItem(key).value=value;
    $("perfError").textContent="CPU 시작·중지 제한과 앱 메모리 상한 해제 · "+values.context+" 컨텍스트 · 시스템 최소 여유 1GiB 또는 전체 RAM의 5% 보호는 유지. 저장하면 적용됩니다.";
  };
  $("perfLowMemory").onclick=()=>{
    const cpu=navigator.hardwareConcurrency||2;
    const values={...data.values,threads:cpu>=8?4:cpu>=4?2:1,start:0,stop:0,seconds:8,
      reserve:0.25,limit:0,context:3072};
    for(const [key,value] of Object.entries(values))$("perfForm").elements.namedItem(key).value=value;
    $("perfError").textContent="대형 모델 저메모리 모드 · 3072 컨텍스트 · RAM 0.50GiB / 커밋 0.50GiB 비상 보호 · 가상 메모리 사용 시 느려질 수 있습니다. "+
      (Number.isFinite(data.ram.commit_available)?"저장하면 적용됩니다.":"Windows 커밋 미측정: 기존 1GiB 이상 보호가 유지됩니다.");
  };
  $("perfReset").onclick=()=>{
    for(const [key,value] of Object.entries(data.defaults))$("perfForm").elements.namedItem(key).value=value;
    $("perfError").textContent="저장하면 기본값으로 돌아갑니다.";
  };
  if(!kvRunning){
    $("kvModel").replaceChildren(new Option(data.kv_model,data.kv_model));
    if($("kvPanel").open)readKv();
  }
  $("perfDialog").showModal();
};
$("perfCancel").onclick=()=>$("perfDialog").close();
$("perfForm").onsubmit=async event=>{
  event.preventDefault();
  const values=Object.fromEntries([...new FormData(event.target)].filter(([key])=>key in perfLabels).map(([key,value])=>[key,Number(value)]));
  const picked=$("perfModel").selectedOptions[0];
  const model=picked&&!picked.disabled?picked.value:"";
  if(!model&&[...$("perfModel").options].some(option=>!option.disabled)){$("perfError").textContent="설치된 모델을 선택한 뒤 저장하세요.";return;}
  $("perfSave").disabled=true;
  try{
    const saved=await api("engine-performance",model?{values,model}:{values});
    if(saved.model_installed&&[...$("chatModel").options].some(option=>option.value===saved.model))$("chatModel").value=saved.model;
    modelTouched=false;
    showActiveModel(saved);
    updateQuickModel();
    $("perfDialog").close();
    notice(saved.model_name+"으로 저장했습니다. 다음 AI 요청부터 적용됩니다.");
  }catch(error){$("perfError").textContent=error.message;}
  finally{$("perfSave").disabled=false;}
};


// Offline code builder. Parsing and assembly do not load an AI model.
let nocodeResult=null,nocodeSerial=0,nocodeJobSerial=0,nocodeBusy=false;
function nocodeJobSnapshot(){
  return JSON.stringify({
    role:$("nocodeRole").value,
    kind:nocodeKind(),
    columns:nocodeColumns(),
    method:$("nocodeMethod").value,
    url:$("nocodeUrl").value,
    html:$("nocodeHtml").value,
    fetch:$("nocodeHtmlFetch").value,
    selector:$("nocodeSelector").value,
    steps:nocodeSteps(),
    pandas:nocodePandas(),
  });
}
function nocodeKind(){
  const picked=$("nocodeKind").value;
  if(picked!=="job"&&picked!=="auto")return picked;
  const text=$("nocodeHtml").value.trim().replace(/^```(?:html|json|xml)?[ \t]*\r?\n/i,"").trimStart();
  if(text.startsWith("<"))return "html";
  if(text.startsWith("{")||text.startsWith("[")||text.startsWith("```"))return "json";
  return nocodeResult?.kind==="html"?"html":"json";
}
function invalidateNocode(keepColumns=false){
  nocodeSerial++;
  nocodeResult=null;
  for(const id of ["nocodeCsv","nocodePy","nocodeCopy","nocodeUse"])$(id).disabled=true;
  $("nocodeResults").replaceChildren();
  $("nocodeCodeBox").hidden=true;
  $("nocodeCode").textContent="";
  if(!keepColumns)$("nocodeColumns").replaceChildren();
  $("nocodeStatus").textContent="HTML 또는 JSON을 붙여 넣으세요.";
}
function addNocodeField(){
  if($("nocodeFields").children.length>=30)return;
  const row=node("div","","nocodeField");
  for(const [key,placeholder,value] of [["name","컬럼명",""],["selector","하위 CSS (선택)",""],["attribute","text, href, value","text"]]){
    const input=document.createElement("input");
    input.dataset.field=key;input.placeholder=placeholder;input.setAttribute("aria-label",placeholder);input.value=value;
    row.append(input);
  }
  const remove=node("button","삭제");remove.type="button";
  remove.onclick=()=>{row.remove();invalidateNocode(true);};
  row.append(remove);$("nocodeFields").append(row);invalidateNocode(true);
}
function addNocodeStep(call="click_element"){
  if($("nocodeSteps").children.length>=20)return;
  const row=node("div","","nocodeField");
  const calls=document.createElement("select");
  calls.dataset.field="call";
  for(const name of ["click_element","set_input_value","select_dropdown_by_text","wait_for_page_load","wait_for_element_to_disappear","find_element","file_save"])calls.append(new Option(name,name));
  calls.value=call;
  const by=document.createElement("select");
  by.dataset.field="by";
  for(const [value,label] of [["id","ID"],["class","CLASS"],["css","CSS"],["name","NAME"],["xpath","XPATH"]])by.append(new Option(label,value));
  const identifier=document.createElement("input");
  identifier.dataset.field="identifier";identifier.placeholder="요소 ID 또는 CSS";identifier.setAttribute("aria-label","요소");
  const value=document.createElement("input");
  value.dataset.field="value";value.placeholder="입력값";value.setAttribute("aria-label","입력값");
  const remove=node("button","삭제");remove.type="button";
  remove.onclick=()=>row.remove();
  row.append(calls,by,identifier,value,remove);
  $("nocodeSteps").append(row);
}
function nocodeColumns(){
  return [...$("nocodeColumns").querySelectorAll("input:checked")].map(input=>input.dataset.name).filter(Boolean);
}
function showNocode(result){
  nocodeResult=result;
  if(result.kind==="html"||result.kind==="json"||result.kind==="openapi"){
    const options=[...new Set([result.selector,...(result.candidates||[])].filter(value=>value!==undefined&&value!==null&&value!==""))];
    const described=new Map((result.candidate_info||[]).map(item=>[item.selector,item]));
    $("nocodeCandidates").replaceChildren(...(options.length?options:[""]).map(css=>{
      const info=described.get(css);
      const rows=info&&Number.isInteger(info.rows)?` · 예상 ${info.rows}행`:"";
      const label=info?`${info.kind} ${info.count}개${rows} · ${css}${info.name?" · name="+info.name:""}${info.attr?" · "+info.attr:""}${info.sample?" · "+info.sample:""}`:(css||"배열 전체");
      return new Option(label,css);
    }));
    if(result.selector)$("nocodeCandidates").value=result.selector;
    if(result.selector)$("nocodeSelector").value=result.selector;
    const selected=new Set(result.columns||[]);
    const suggestions=result.suggestions?.length?result.suggestions:(result.columns||[]).map(name=>({name}));
    const known=new Map(suggestions.map(item=>[item.name,item]));
    const ordered=[
      ...(result.columns||[]).filter(name=>known.has(name)).map(name=>known.get(name)),
      ...suggestions.filter(item=>!selected.has(item.name)),
    ];
    $("nocodeColumns").replaceChildren(...ordered.map(item=>{
      const label=document.createElement("label");
      const input=document.createElement("input");
      input.type="checkbox";input.dataset.name=item.name;input.checked=!item.secret&&selected.has(item.name);
      const up=document.createElement("button");
      up.type="button";up.textContent="위로";up.setAttribute("aria-label",item.name+" 위로");
      up.onclick=()=>{const prev=label.previousElementSibling;if(prev)label.parentElement.insertBefore(label,prev);invalidateNocode(true);};
      label.append(input,document.createTextNode(item.name+(item.secret?" · 제외":"")),up);
      input.onchange=()=>invalidateNocode(true);
      return label;
    }));
  }
  const table=node("table","");
  if(result.columns?.length){
    const head=node("thead",""),tr=node("tr","");
    for(const [i,value] of result.columns.entries())tr.append(node("th",value,"syntax-csv-"+i%10));
    head.append(tr);table.append(head);
    const tbody=node("tbody","");
    for(const values of result.rows||[]){
      const row=node("tr","");
      for(const [i,value] of values.entries())row.append(node("td",String(value),"syntax-csv-"+i%10));
      tbody.append(row);
    }
    table.append(tbody);
  }
  $("nocodeResults").replaceChildren(table);
  const notes=(result.notes||[]).join(" · ");
  const countLabel=result.kind==="json"?"확인된 완전한 레코드 "+(result.count??0)+"행":"표본 "+(result.count??0)+"행";
  $("nocodeStatus").textContent=[countLabel,(result.columns||[]).length+"열",result.selector||result.mode||"",result.filename||"","AI 미사용",notes].filter(Boolean).join(" · ");
  $("nocodeCodeBox").hidden=!result.code;
  if(result.code){if(!renderSyntax(result.code,"Python",$("nocodeCode")))$("nocodeCode").textContent=result.code;}
  else $("nocodeCode").textContent="";
  for(const id of ["nocodeCsv","nocodePy","nocodeCopy","nocodeUse"])$(id).disabled=!result.code;
  if(result.similar)showSimilar(result.similar);
  if(result.method)$("nocodeMethod").value=result.method;
  if(result.url)$("nocodeUrl").value=result.url;
  if(Array.isArray(result.params))$("nocodeParams").value=result.params.join(", ");
  if(result.kind==="json"||result.kind==="html"){
    const join=$("nocodeJoin");
    const others=(result.candidates||[]).filter(value=>value&&value!==result.selector);
    if(result.join&&result.join!==result.selector&&!others.includes(result.join))others.push(result.join);
    join.replaceChildren(new Option("이어 붙이지 않음",""), ...others.map(value=>new Option(value,value)));
    join.value=[...join.options].some(option=>option.value===result.join)?result.join:"";
    if(typeof result.on==="string")$("nocodeMergeOn").value=result.on;
  }
}
function similarEvidence(item){
  const rows=(item.evidence||[]).filter(row=>row&&typeof row.file==="string"&&row.file&&Number.isInteger(row.line)&&row.line>0);
  if(!rows.length)return "";
  return rows.map(row=>row.agency?row.agency+" · "+row.file+":"+row.line:row.file+":"+row.line).join(" · ");
}
function similarWays(item){
  const rows=(item.ways||[]).filter(name=>typeof name==="string"&&name&&name!=="sum"&&name!=="pandas_sum"&&!name.endsWith(".sum"));
  if(!rows.length)return "";
  return rows.join(" · ");
}
function showSimilar(items){
  $("nocodeSimilar").replaceChildren(...items.map(item=>{
    const box=document.createElement("details");
    const title=node("summary",(item.learned?"학습 "+item.agencies+"개 기관 · ":"공통 레시피 · ")+item.label);
    const pre=node("pre",item.code);
    const use=node("button","이 패턴 반영");
    use.type="button";
    use.onclick=()=>applyPattern(item);
    box.append(title,pre,use);
    if(typeof item.block==="string"&&item.block.trim()){
      const insert=node("button","코드만 넣기");
      insert.type="button";
      insert.onclick=()=>placeInEditor(item.block,true);
      box.append(insert,node("small","재사용 · "+item.block.trim()));
    }
    const ways=similarWays(item);
    if(ways)box.append(node("small","처리 · "+ways));
    const evidence=similarEvidence(item);
    if(evidence)box.append(node("small","참고 · "+evidence));
    return box;
  }));
}
function openNocodeExtra(){
  $("nocodeAdvanced").open=true;
  $("nocodePandasAdvanced").open=true;
}
function applyPattern(item){
  const code=item.code||"";
  if(/requests\.(?:request\(\s*'POST'|post\b)/.test(code))$("nocodeMethod").value="POST";
  if(/requests\.(?:request\(\s*'GET'|get\b)/.test(code))$("nocodeMethod").value="GET";
  if(/drop_duplicates/.test(code))$("nocodeDedupe").checked=true;
  if(/sort_values/.test(code)){
    $("nocodeSort").checked=true;
    const column=(code.match(/sort_values\(\s*(?:by=\[)?['"]([^'"\n]{1,40})['"]/)||[])[1];
    if(column&&!/api[_-]?key|password|token|secret|cookie|bearer/i.test(column)){$("nocodeSortColumn").value=column;openNocodeExtra();}
    if(/ascending\s*=\s*False/.test(code)){$("nocodeSortOrder").value="desc";openNocodeExtra();}
  }
  if(/to_numeric/.test(code))$("nocodeNumeric").checked=true;
  if(/fillna/.test(code))$("nocodeFill").checked=true;
  if(/to_datetime/.test(code))$("nocodeDates").checked=true;
  const call=(code.match(/common\.([A-Za-z_]+)/)||[])[1];
  if(call&&$("nocodeRole").value==="VALID"){
    $("nocodeKind").value="job";
    syncNocodeKind();
    addNocodeStep(call);
  }
  let note="패턴을 조립 설정에 반영했습니다. 인증값과 기관 고유값은 넣지 않았습니다.";
  if(/json_normalize|record_path/.test(code))note="중첩 목록은 추출 위치에서 그 경로를 고르세요.";
  const flat=(code.match(/json_normalize\(\s*frame\[['"]([^'"\n]{1,40})['"]\]/)||[])[1];
  if(flat&&!/api[_-]?key|password|token|secret|cookie|bearer/i.test(flat)){
    $("nocodeFlattenColumn").value=flat;
    openNocodeExtra();
    note="추가 가공에 펼칠 JSON 열을 넣었습니다. 안의 목록은 추출 위치에서 고르세요.";
  }
  const on=(code.match(/\bon\s*=\s*['"]([A-Za-z_][A-Za-z0-9_]{0,40})['"]/)||[])[1];
  if(/\bmerge\b/.test(code)||/\bconcat\b/.test(code)){
    if(on)$("nocodeMergeOn").value=on;
    openNocodeExtra();
    note=on?"맞출 열에 "+on+"을 넣었습니다. 고급 설정에서 이어 붙일 위치를 고르세요.":"고급 설정에서 이어 붙일 위치를 고르세요.";
  }
  if(/groupby|value_counts/.test(code)){
    const column=(code.match(/groupby\(\s*['"]([^'"\n]{1,40})['"]/)||[])[1];
    const secret=/api[_-]?key|password|token|secret|cookie|bearer/i;
    if(column&&!secret.test(column))$("nocodeCountColumn").value=column;
    openNocodeExtra();
    note="추가 가공에 건수 열을 넣었습니다.";
  }
  if(/str\.contains/.test(code)){
    const column=(code.match(/\[['"]([^'"\n]{1,40})['"]\]/)||[])[1];
    const text=(code.match(/str\.contains\(\s*['"]([^'"\n]{1,80})['"]/)||[])[1];
    const secret=/api[_-]?key|password|token|secret|cookie|bearer/i;
    if(column&&!secret.test(column))$("nocodeKeepColumn").value=column;
    if(text&&!secret.test(text))$("nocodeKeepText").value=text;
    openNocodeExtra();
    note="추가 가공에 남길 행을 넣었습니다. 포함할 글자를 비우면 그 열이 빈 행을 뺍니다.";
  }
  $("nocodeStatus").textContent=note;
}
function nocodePandas(){
  const pandas=["nocodeNumeric","nocodeDedupe","nocodeSort","nocodeFill","nocodeDates"].filter(id=>$(id).checked).map(id=>$(id).value);
  const renameFrom=$("nocodeRenameFrom").value.trim(), renameTo=$("nocodeRenameTo").value.trim();
  const rename=[];
  if(renameFrom||renameTo){pandas.push("rename");rename.push({from:renameFrom,to:renameTo});}
  const keepColumn=$("nocodeKeepColumn").value.trim(), keepText=$("nocodeKeepText").value.trim();
  const keep=keepColumn||keepText?{column:keepColumn,text:keepText}:undefined;
  const countColumn=$("nocodeCountColumn").value.trim();
  const count=countColumn?{column:countColumn}:undefined;
  const flattenColumn=$("nocodeFlattenColumn").value.trim();
  const flatten=flattenColumn?{column:flattenColumn}:undefined;
  const sortColumn=$("nocodeSortColumn").value.trim();
  const descending=$("nocodeSortOrder").value==="desc";
  if((sortColumn||descending)&&!pandas.includes("sort"))pandas.push("sort");
  const sort=pandas.includes("sort")?{column:sortColumn,descending}:undefined;
  const stripColumn=$("nocodeStripColumn").value.trim();
  const strip=stripColumn?{column:stripColumn}:undefined;
  const replaceColumn=$("nocodeReplaceColumn").value.trim();
  const replaceOld=$("nocodeReplaceOld").value;
  const replaceNew=$("nocodeReplaceNew").value;
  const replaceText=replaceColumn||replaceOld||replaceNew?{column:replaceColumn,old:replaceOld,new:replaceNew}:undefined;
  const splitColumn=$("nocodeSplitColumn").value.trim();
  const splitSep=$("nocodeSplitSep").value;
  const split=splitColumn||splitSep?{column:splitColumn,sep:splitSep}:undefined;
  return {pandas, rename, keep, count, flatten, sort, strip, replace:replaceText, split};
}
async function placeInEditor(code, merge){
  if(!code)return;
  const view=$("codeview");
  if(view.readOnly){notice("읽기 전용 편집기입니다. 코드를 복사해 사용하세요.");return;}
  if(openPath&&!/\.py$/i.test(openPath)){
    notice("Python 코드는 Python 파일에만 넣습니다. 복사하거나 새 파일로 저장하세요.");
    return;
  }
  const before=view.value, start=view.selectionStart, end=view.selectionEnd;
  const path=openPath, revision=diskRevision;
  if(/\.py$/i.test(path)&&(before.trim()||start!==end)){
    let merged;
    try{
      merged=await api("nocode-merge",{base:before, generated:code, path, revision, selection:start===end?null:{start,end,encoding:"utf16"}});
    }catch(error){
      notice("오류코드 "+(error.info?.code||699)+" · "+error.message);
      return;
    }
    if(editorText()!==before||openPath!==path||diskRevision!==revision){
      notice("편집기 내용이 바뀌어 병합을 보류했습니다.");
      return;
    }
    const panel=$("editdiff");
    panel.hidden=false;
    const review=diffNode(merged.diff||"변경 없음",{target:path,after:false,expected:merged.code});
    const apply=node("button", merged.preserved?"원본 유지":merged.held?"코드 복사":"검토 후 병합");
    apply.type="button";
    apply.onclick=async()=>{
      if(editorText()!==before||openPath!==path||diskRevision!==revision){
        notice("편집기 내용이 바뀌어 병합을 보류했습니다.");
        return;
      }
      if(merged.preserved){
        notice("문법 오류가 있는 원본은 그대로 둡니다.");
        return;
      }
      if(merged.held){
        try{await navigator.clipboard.writeText(code);}catch(error){notice(error.message);return;}
        downloadFile("job.py", code, "text/plain;charset=utf-8");
        notice("겹치는 이름이 있어 편집기는 유지했습니다. 코드를 복사하고 새 파일로 저장했습니다.");
        return;
      }
      view.value=merged.code;
      view.focus();
      view.setSelectionRange(merged.code.length, merged.code.length);
      view.dispatchEvent(new Event("input"));
      lineNumbers(merged.code);
      notice((merged.notes||[]).join(" ")||"검토한 병합을 편집기에 넣었습니다. 저장은 직접 하세요.");
    };
    panel.replaceChildren(review, apply);
    if($("nocodeDialog").open)$("nocodeDialog").close();
    notice((merged.notes||[]).join(" ")+" 편집기는 아직 바꾸지 않았습니다.");
    return;
  }
  let next=code.replace(/\s+$/,"")+"\n", note="편집기에 넣었습니다. 검사 후 저장하고, 실행은 직접 하세요.";
  try{
    if(start!==end){
      next=before.slice(0,start)+next+before.slice(end);
    }else if(before.trim()){
      const gap=before.endsWith("\n")?"\n":"\n\n";
      next=before+gap+next;
    }
  }catch(error){
    notice("오류코드 "+(error.info?.code||699)+" · "+error.message);
    return;
  }
  view.value=next;
  view.focus();
  const pos=next.length;
  view.setSelectionRange(pos,pos);
  view.dispatchEvent(new Event("input"));
  lineNumbers(next);
  notice(note);
}
async function runNocode(auto){
  if(nocodeBusy)return;
  const text=$("nocodeHtml").value.trim().replace(/^```(?:html|json|xml)?[ \t]*\r?\n|\r?\n```$/gi,"");
  const kind=nocodeKind();
  if(!text.trim()){invalidateNocode();$("nocodeStatus").textContent="HTML 또는 JSON 원문을 붙여넣어 주세요.";return;}
  const fields=[...$("nocodeFields").children].map(row=>Object.fromEntries([...row.querySelectorAll("input")].map(input=>[input.dataset.field,input.value.trim()]))).filter(field=>field.name);
  const columnBox=$("nocodeColumns").querySelector("input");
  const columns=auto||!columnBox?null:nocodeColumns();
  invalidateNocode(true);
  const serial=nocodeSerial;
  nocodeBusy=true;
  $("nocodeAnalyze").disabled=$("nocodePreview").disabled=true;
  $("nocodeStatus").textContent=kind==="json"?"로컬 JSON 분석 중…":"로컬 HTML 분석 중…";
  try{
    if((kind==="json"||kind==="html")&&$("nocodeMergeOn").value.trim()&&!$("nocodeJoin").value){
      $("nocodeStatus").textContent="맞출 열을 쓰려면 이어 붙일 위치를 고르세요.";
      nocodeBusy=false;
      $("nocodeAnalyze").disabled=$("nocodePreview").disabled=false;
      return;
    }
    const payload={html:text,selector:$("nocodeSelector").value,mode:$("nocodeMode").value,fields:fields.length?fields:null,columns};
    if((kind==="json"||kind==="html")&&$("nocodeJoin").value){
      payload.join=$("nocodeJoin").value;
      const on=$("nocodeMergeOn").value.trim();
      if(on)payload.on=on;
    }
    const result=await api(kind==="json"?"nocode-json":"nocode-html",payload);
    if(serial!==nocodeSerial)return;
    showNocode(result);
  }catch(error){
    if(serial===nocodeSerial)$("nocodeStatus").textContent="오류코드 "+(error.info?.code||699)+" · "+error.message;
  }finally{
    nocodeBusy=false;
    $("nocodeAnalyze").disabled=$("nocodePreview").disabled=false;
  }
}
function nocodeSteps(){
  return [...$("nocodeSteps").children].map(row=>{
    const data={};
    for(const input of row.querySelectorAll("input,select"))data[input.dataset.field]=input.value.trim();
    return data;
  });
}
function syncNocodeKind(){
  const job=$("nocodeKind").value==="job";
  $("nocodeJob").hidden=!job;
  $("nocodePasteLabel").textContent=job?"입수·검증용 표본":$("nocodeKind").value==="json"?"JSON 원문":"HTML 또는 JSON 원문";
  const valid=$("nocodeRole").value==="VALID";
  $("nocodePyBox").hidden=valid;
  $("nocodeValidBox").hidden=!valid;
  if(valid&&!$("nocodeSteps").children.length){addNocodeStep("click_element");addNocodeStep("file_save");}
}
let nocodeAutoTimer;
function scheduleNocode(){
  clearTimeout(nocodeAutoTimer);
  if($("nocodeKind").value!=="auto"||!$("nocodeHtml").value.trim())return;
  $("nocodeStatus").textContent="자동으로 추출 위치와 열을 고르는 중…";
  nocodeAutoTimer=setTimeout(()=>{
    if(!$("nocodeDialog").open||$("nocodeKind").value!=="auto")return;
    if(nocodeBusy)scheduleNocode();
    else runNocode(true);
  },450);
}
$("nocodeOpen").onclick=()=>{
  $("nocodeDialog").showModal();
  syncNocodeKind();
  if(!nocodeResult)scheduleNocode();
  $("nocodeHtml").focus();
};
$("nocodeClose").onclick=()=>$("nocodeDialog").close();
$("nocodeKind").onchange=()=>{
  syncNocodeKind();
  $("nocodeHtml").oninput();
};
$("nocodeRole").onchange=()=>{syncNocodeKind();nocodeJobSerial++;};
$("nocodeHtmlFetch").onchange=()=>nocodeJobSerial++;
$("nocodeFromEditor").onclick=()=>{
  const v=$("codeview");
  $("nocodeHtml").value=v.value.slice(v.selectionStart,v.selectionEnd)||v.value;
  $("nocodeHtml").oninput();
};
$("nocodeHtml").oninput=()=>{
  $("nocodeCandidates").replaceChildren(new Option("자동 분석 후 선택",""));
  $("nocodeJoin").replaceChildren(new Option("이어 붙이지 않음",""));
  $("nocodeMergeOn").value="";
  $("nocodeSelector").value="";
  $("nocodeMode").value="auto";
  $("nocodeFields").replaceChildren();
  invalidateNocode();
  scheduleNocode();
};
$("nocodeSelector").oninput=()=>invalidateNocode(true);
$("nocodeMode").onchange=()=>invalidateNocode(true);
$("nocodeFields").oninput=()=>invalidateNocode(true);
$("nocodeAddField").onclick=addNocodeField;
$("nocodeAddStep").onclick=()=>addNocodeStep();
$("nocodeCandidates").onchange=()=>{
  $("nocodeSelector").value=$("nocodeCandidates").value;
  $("nocodeMode").value="auto";
  $("nocodeColumns").replaceChildren();
  runNocode(false);
};
$("nocodeJoin").onchange=()=>{
  $("nocodeColumns").replaceChildren();
  runNocode(false);
};
$("nocodeMergeOn").onchange=()=>{
  $("nocodeColumns").replaceChildren();
  runNocode(false);
};
$("nocodeAnalyze").onclick=()=>{clearTimeout(nocodeAutoTimer);runNocode(true);};
$("nocodePreview").onclick=()=>runNocode(false);
function nocodeCsvName(){
  const name=String(nocodeResult?.filename||"");
  return /^[\w.-]{1,80}$/.test(name)?(name.toLowerCase().endsWith(".csv")?name:name+".csv"):"result.csv";
}
$("nocodeCsv").onclick=()=>{if(nocodeResult?.csv)downloadFile(nocodeCsvName(),"\ufeff"+nocodeResult.csv,"text/csv;charset=utf-8");};
$("nocodePy").onclick=()=>{if(nocodeResult?.code)downloadFile(nocodeResult.kind==="json"?"parse_json.py":nocodeResult.kind==="job"?"job.py":"parse_html.py",nocodeResult.code,"text/plain;charset=utf-8");};
$("nocodeCopy").onclick=async()=>{if(nocodeResult?.code){try{await navigator.clipboard.writeText(nocodeResult.code);notice("Python 코드 복사 완료");}catch(error){notice(error.message);}}};
$("nocodeUse").onclick=()=>{if(nocodeResult?.code)placeInEditor(nocodeResult.code,true);};
$("nocodeRecommend").onclick=async()=>{
  const serial=++nocodeJobSerial;
  const snapshot=nocodeJobSnapshot();
  try{
    const payload={role:$("nocodeRole").value,question:$("nocodeParams").value||$("nocodeRole").value,url:$("nocodeUrl").value};
    const agency=$("nocodeAgency").value.trim();
    if(agency)payload.agency=agency;
    const result=await api("nocode-similar",payload);
    if(serial!==nocodeJobSerial||snapshot!==nocodeJobSnapshot()){
      $("nocodeStatus").textContent="입력이 바뀌어 이전 추천은 표시하지 않습니다.";
      return;
    }
    showSimilar(result.similar||[]);
    $("nocodeStatus").textContent="유사 코드 "+(result.similar||[]).length+"건 · 값은 복사하지 않습니다 · AI 미사용";
  }catch(error){
    if(serial===nocodeJobSerial)$("nocodeStatus").textContent="오류코드 "+(error.info?.code||699)+" · "+error.message;
  }
};
$("nocodeAssemble").onclick=async()=>{
  if(nocodeBusy)return;
  const serial=++nocodeJobSerial;
  const snapshot=nocodeJobSnapshot();
  nocodeBusy=true;
  $("nocodeAssemble").disabled=true;
  $("nocodeStatus").textContent="업무 코드 조립 중…";
  try{
    const kind=$("nocodeRole").value==="VALID"?"valid":nocodeKind();
    let parsed=nocodeResult;
    const fields=[...$("nocodeFields").children].map(row=>Object.fromEntries([...row.querySelectorAll("input")].map(input=>[input.dataset.field,input.value.trim()]))).filter(field=>field.name);
    const columns=nocodeColumns();
    if(kind!=="valid"&&$("nocodeHtml").value.trim()){
      const payload={html:$("nocodeHtml").value,selector:$("nocodeSelector").value,mode:$("nocodeMode").value,fields:fields.length?fields:null,columns:$("nocodeColumns").querySelector("input")?columns:null};
      if((kind==="json"||kind==="html")&&$("nocodeMergeOn").value.trim()&&!$("nocodeJoin").value)throw new Error("맞출 열을 쓰려면 이어 붙일 위치를 고르세요.");
      if((kind==="json"||kind==="html")&&$("nocodeJoin").value){
        payload.join=$("nocodeJoin").value;
        const on=$("nocodeMergeOn").value.trim();
        if(on)payload.on=on;
      }
      parsed=await api(kind==="json"?"nocode-json":"nocode-html",payload);
    }
    if(serial!==nocodeJobSerial||snapshot!==nocodeJobSnapshot()){
      $("nocodeStatus").textContent="입력이 바뀌어 이전 조립 결과는 표시하지 않습니다.";
      return;
    }
    const result=await api("nocode-build",{
      role:$("nocodeRole").value,method:$("nocodeMethod").value,url:$("nocodeUrl").value,
      params:$("nocodeParams").value.split(",").map(item=>item.trim()).filter(Boolean),
      job:$("nocodeJobName").value,date_format:$("nocodeDate").value,filename:$("nocodeFile").value,
      base_day:$("nocodeBaseDay").value.trim(),day_shift:$("nocodeDayShift").value,query_range:$("nocodeQueryRange").value,day_repeat:$("nocodeDayRepeat").value,
      html_fetch:$("nocodeHtmlFetch").value,
      ...nocodePandas(),
      columns:parsed?.columns||columns,sample_rows:(parsed?.rows||[]).slice(0,200),data_rows:parsed?.data_rows||parsed?.rows||[],sample_columns:parsed?.columns||[],
      source:kind==="html"?"html":"json",html_code:kind==="html"?parsed?.code||"":"",json_code:kind==="json"?parsed?.code||"":"",
      steps:$("nocodeRole").value==="VALID"?nocodeSteps():[],question:$("nocodeParams").value
    });
    if(serial!==nocodeJobSerial||snapshot!==nocodeJobSnapshot()){
      $("nocodeStatus").textContent="입력이 바뀌어 이전 조립 결과는 표시하지 않습니다.";
      return;
    }
    showNocode(result);
  }catch(error){
    if(serial===nocodeJobSerial)$("nocodeStatus").textContent="오류코드 "+(error.info?.code||699)+" · "+error.message;
  }
  finally{nocodeBusy=false;$("nocodeAssemble").disabled=false;}
};
