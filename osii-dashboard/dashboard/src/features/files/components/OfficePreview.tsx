import { useEffect, useRef, useState, type ReactNode } from "react";
import { Alert, Box, Button, LinearProgress, Stack, Typography } from "@mui/material";
import { useVirtualizer } from "@tanstack/react-virtual";
import { OriginalLink, readerHeight, ScrollDocument } from "./ScrollDocument";
import { attr, elements, openOffice, type OfficeContent, type OfficePackage } from "./officePackage";

function Picture({ file, path }: { file: OfficePackage; path: string }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    let active = true;
    let link: string | undefined;
    file.image(path).then(blob => {
      if (active) setSrc(link = URL.createObjectURL(blob));
    }).catch(() => { if (active) setSrc(""); });
    return () => { active = false; if (link) URL.revokeObjectURL(link); };
  }, [file, path]);
  return src === "" ? <small>[Image unavailable]</small> : src ?
    <img alt="Embedded image" src={src} style={{ maxWidth: "100%", maxHeight: "54vh", display: "block", margin: "auto" }} /> : null;
}

const paper = {
  bgcolor: "white", color: "#192637", boxShadow: 1, mx: "auto", maxWidth: 900, overflowWrap: "anywhere",
  "& p": { m: 0, py: .45, whiteSpace: "pre-wrap", minHeight: "1em" },
  "& table": { width: "100%", borderCollapse: "collapse", tableLayout: "fixed" },
  "& td": { px: 1, border: "1px solid #ced7e1" }, "& tr:first-of-type": { bgcolor: "#eff4fa", fontWeight: 600 },
};

// A reflowed reading view. Preserve paragraphs, heading hierarchy, tables
// and image order without attempting to reproduce Office's print layout.
function Block({ node, content, file }: { node: Element; content: OfficeContent; file: OfficePackage }) {
  function render(el: Element, index: number): ReactNode {
    const children = () => Array.from(el.children).map(render);
    switch (el.localName) {
      case "t": return el.textContent;
      case "br": case "cr": return <br key={index} />;
      case "tab": return "\t";
      case "blip": {
        const path = content.rels.get(attr(el, "embed") ?? "");
        return path ? <Picture key={index} file={file} path={path} /> : null;
      }
      case "tbl": return <table key={index}><tbody>{Array.from(el.children).filter(child => child.localName === "tr").map(render)}</tbody></table>;
      case "tr": return <tr key={index}>{Array.from(el.children).filter(child => child.localName === "tc").map(render)}</tr>;
      case "tc": return <td key={index}>{children()}</td>;
      case "p": {
        const style = attr(elements(el, "pStyle")[0], "val") ?? "";
        if (/^(title|heading ?1)$/i.test(style)) return <h2 key={index}>{children()}</h2>;
        if (/^(subtitle|heading)/i.test(style)) return <h3 key={index}>{children()}</h3>;
        return <p key={index}>{elements(el, "numPr").length ? "• " : null}{children()}</p>;
      }
      case "r": return elements(el, "b").length ? <strong key={index}>{children()}</strong> : children();
      case "del": case "fallback": case "Fallback": case "extLst": case "spPr": return null;
      default: return children();
    }
  }
  const placeholder = attr(elements(node, "ph")[0], "type");
  return <div style={placeholder === "title" || placeholder === "ctrTitle" ?
    { fontSize: "1.55em", fontWeight: 650, color: "#235070" } : undefined}>{render(node, 0)}</div>;
}

function Slide({ file, path }: { file: OfficePackage; path: string }) {
  const [content, setContent] = useState<OfficeContent | null>();
  useEffect(() => {
    let live = true;
    file.read(path).then(value => { if (live) setContent(value); }).catch(() => { if (live) setContent(null); });
    return () => { live = false; };
  }, [file, path]);
  return <Box sx={{ ...paper, minHeight: "min(48vw, 485px)", px: "5%", py: 3, fontSize: "1.12rem" }}>
    {content === null ? <Alert severity="warning">Slide unavailable. Open the original for full layout.</Alert> :
      !content ? <LinearProgress /> : content.blocks.map((node, i) => <Block key={i} node={node} content={content} file={file} />)}
  </Box>;
}

function Word({ file, content, compact }: { file: OfficePackage; content: OfficeContent; compact: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const list = useVirtualizer({ count: content.blocks.length, getScrollElement: () => viewport.current,
    estimateSize: () => 48, overscan: 6 });
  const visible = list.getVirtualItems();
  return <Box ref={viewport} role="region" aria-label="Word document" tabIndex={0}
    sx={{ height: readerHeight(compact), overflow: "auto", overflowAnchor: "none", bgcolor: "#e2e8f0", p: 1.5 }}>
    <Box sx={{ ...paper, px: "5%", py: 3, minHeight: "100%", lineHeight: 1.65 }}>
      <div style={{ height: list.getTotalSize() }}>
        <div style={{ transform: "translateY(" + (visible[0]?.start ?? 0) + "px)" }}>
          {visible.map(item => <div key={item.key} ref={list.measureElement} data-index={item.index} style={{ display: "flow-root" }}>
            <Block node={content.blocks[item.index]} content={content} file={file} />
          </div>)}
        </div>
      </div>
    </Box>
  </Box>;
}

export default function OfficePreview({ url, slides, compact, page, onPageChange }: {
  url: string; slides: boolean; compact: boolean; page: number; onPageChange?: (n: number) => void;
}) {
  const [file, setFile] = useState<OfficePackage>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    openOffice(url, slides, controller.signal).then(result => {
      if (!controller.signal.aborted) setFile(result);
    }).catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [url, slides, retry]);
  const actions = <Stack direction="row" alignItems="center" ml="auto" gap={1}>
    <Typography variant="caption" color="text.secondary">Reading view · layout may differ</Typography>
    <OriginalLink url={url} />
  </Stack>;
  if (error) return <Alert severity="warning" action={<><Button onClick={() => setRetry(n => n + 1)}>Retry</Button>
    <OriginalLink url={url} /></>}>Could not preview the original. {error}</Alert>;
  if (!file) return <LinearProgress aria-label="Opening document" />;
  if (file.word) return <Stack>{actions}<Word file={file} content={file.word} compact={compact} /></Stack>;
  return <ScrollDocument name="Slide" count={file.paths.length} compact={compact} page={page}
    onPageChange={onPageChange} actions={() => actions}
    render={n => <Slide file={file} path={file.paths[n - 1]} />} />;
}
