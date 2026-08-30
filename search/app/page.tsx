"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type SetOption = { project: string; set_name: string; count: number };
type Meta = { files: number; pages: number; indexed_at: string | null; projects: { name: string; count: number }[]; sets: SetOption[] };
type SearchResult = {
  id: number; file_id: number; project: string; set_name: string; source_name: string;
  page_number: number; snippet: string; text: string; thumbnail_url: string; pdf_url: string;
  score: number; match_type: "exact" | "fuzzy"; low_confidence: boolean; ocr_confidence: number | null;
};

const API = "http://127.0.0.1:8765";

function escapeRegExp(value: string) { return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
function Highlight({ text, query }: { text: string; query: string }) {
  const terms = query.trim().split(/\s+/).filter(Boolean);
  if (!terms.length) return <>{text}</>;
  const re = new RegExp(`(${terms.map(escapeRegExp).join("|")})`, "gi");
  return <>{text.split(re).map((part, index) => terms.some((term) => part.toLocaleLowerCase() === term.toLocaleLowerCase()) ? <mark key={index}>{part}</mark> : part)}</>;
}

export default function Home() {
  const [query, setQuery] = useState("");
  const [project, setProject] = useState("");
  const [setName, setSetName] = useState("");
  const [meta, setMeta] = useState<Meta | null>(null);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState<SearchResult | null>(null);
  const [apiReady, setApiReady] = useState(true);
  const inputRef = useRef<HTMLInputElement>(null);

  const visibleSets = useMemo(() => meta?.sets.filter((item) => !project || item.project === project) ?? [], [meta, project]);

  useEffect(() => {
    fetch(`${API}/api/meta`).then((response) => {
      if (!response.ok) throw new Error("meta"); return response.json();
    }).then((data: Meta) => { setMeta(data); setApiReady(true); }).catch(() => setApiReady(false));
  }, []);
  useEffect(() => {
    if (project && setName && !visibleSets.some((item) => item.set_name === setName)) setSetName("");
  }, [project, setName, visibleSets]);
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); inputRef.current?.focus(); }
      if (event.key === "Escape") setSelected(null);
    };
    window.addEventListener("keydown", shortcut); return () => window.removeEventListener("keydown", shortcut);
  }, []);

  const runSearch = async (event?: FormEvent) => {
    event?.preventDefault(); const clean = query.trim();
    if (!clean) { setMessage("请输入题干中的几个关键词"); setResults([]); inputRef.current?.focus(); return; }
    setLoading(true); setMessage("");
    const params = new URLSearchParams({ q: clean, limit: "60" });
    if (project) params.set("project", project); if (setName) params.set("set", setName);
    try {
      const response = await fetch(`${API}/api/search?${params}`); if (!response.ok) throw new Error("search");
      const data = await response.json(); setResults(data.results);
      setMessage(data.results.length ? `找到 ${data.total} 个相关页面` : "暂时没找到，试试减少关键词或开启全部项目"); setApiReady(true);
    } catch { setApiReady(false); setMessage("检索服务尚未就绪，请通过“启动题库检索”打开本页。"); }
    finally { setLoading(false); }
  };

  return <main className="app-shell">
    <header className="topbar">
      <a className="brand" href="#top" aria-label="题库速查首页"><span className="brand-mark">T</span><span><strong>题库速查</strong><small>TENCENT ASSESSMENT INDEX</small></span></a>
      <div className={`status ${apiReady ? "ready" : "offline"}`}><i />{apiReady ? "本地索引已就绪" : "等待检索服务"}</div>
    </header>

    <section className="hero" id="top">
      <div className="eyebrow"><span>{meta?.pages ?? 546}</span> 页资料·一处搜索</div>
      <h1>记得题干，<br />就能找到答案。</h1>
      <p>输入连续 3–10 个字通常最快。结果会保留原文、套题和页码，可直接回到 PDF 核对。</p>
      <form className="search-form" onSubmit={runSearch}>
        <span className="search-icon" aria-hidden="true">⌕</span>
        <input ref={inputRef} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="例如：品牌定位的核心" aria-label="输入题干关键词" autoFocus />
        <kbd>⌘ K</kbd><button type="submit" disabled={loading}>{loading ? "检索中" : "立即检索"}</button>
      </form>
      <div className="filters" aria-label="检索筛选">
        <label><span>项目</span><select value={project} onChange={(e) => setProject(e.target.value)}><option value="">全部项目</option>{meta?.projects.map((item) => <option key={item.name} value={item.name}>{item.name} ({item.count})</option>)}</select></label>
        <label><span>套题</span><select value={setName} onChange={(e) => setSetName(e.target.value)}><option value="">全部套题</option>{visibleSets.map((item) => <option key={`${item.project}-${item.set_name}`} value={item.set_name}>{item.set_name}</option>)}</select></label>
        <div className="index-stats"><strong>{meta?.files ?? 22}</strong> 份 PDF<span /><strong>{meta?.pages ?? 546}</strong> 页索引</div>
      </div>
    </section>

    <section className="results-section" aria-live="polite">
      <div className="results-head"><div><span className="section-label">SEARCH RESULTS</span><h2>{message || "搜索结果会出现在这里"}</h2></div>{results.length > 0 && <span className="tip">精确匹配优先·容错结果其后</span>}</div>
      {!results.length && !loading ? <div className="empty-state">
        <div className="empty-number">01</div><div><strong>从你记得的部分开始</strong><p>不必输入完整题目，一小段独特的描述就足够。</p></div>
        <div className="empty-number">02</div><div><strong>可以直接看原页</strong><p>图表、复杂排版或 OCR 不确定时，一键打开 PDF 核对。</p></div>
      </div> : <div className="result-grid">{results.map((item, index) => <article className="result-card" key={item.id}>
        <button className="thumb-button" onClick={() => setSelected(item)} aria-label={`预览 ${item.source_name} 第 ${item.page_number} 页`}><img src={`${API}${item.thumbnail_url}`} alt="" loading="lazy" /><span>预览原页</span></button>
        <div className="result-body"><div className="result-meta"><span className="rank">{String(index + 1).padStart(2, "0")}</span><span>{item.project}</span><i /><span>{item.set_name}</span><i /><span>第 {item.page_number} 页</span>{item.low_confidence && <em>建议核对原页</em>}</div>
          <p className="snippet"><Highlight text={item.snippet} query={query} /></p>
          <div className="result-actions"><span className={item.match_type}>{item.match_type === "exact" ? "精确命中" : "容错命中"}</span><button onClick={() => setSelected(item)}>展开识别文字</button><a href={`${API}${item.pdf_url}`} target="_blank" rel="noreferrer">打开 PDF 原页 <b>↗</b></a></div>
        </div>
      </article>)}</div>}
    </section>

    {selected && <div className="modal-backdrop" role="presentation" onMouseDown={() => setSelected(null)}><section className="preview-modal" role="dialog" aria-modal="true" aria-label="页面预览" onMouseDown={(e) => e.stopPropagation()}>
      <header><div><span>{selected.project} / {selected.set_name}</span><strong>{selected.source_name} · 第 {selected.page_number} 页</strong></div><button onClick={() => setSelected(null)} aria-label="关闭预览">×</button></header>
      <div className="preview-content"><div className="page-preview"><img src={`${API}${selected.thumbnail_url}`} alt={`${selected.source_name} 第 ${selected.page_number} 页`} /></div><div className="ocr-text"><span>OCR 识别文字</span><p><Highlight text={selected.text} query={query} /></p></div></div>
      <footer><span>{selected.low_confidence ? "该页识别置信度较低，请以原页为准" : "该页识别结果可用"}</span><a href={`${API}${selected.pdf_url}`} target="_blank" rel="noreferrer">在 PDF 中查看原页 ↗</a></footer>
    </section></div>}
  </main>;
}
