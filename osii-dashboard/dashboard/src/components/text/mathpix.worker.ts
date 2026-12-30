import MarkdownIt from "markdown-it";
import { katex } from "@mdit/plugin-katex";

// Build from the locked parser sources. A precompiled vendor bundle would
// bypass dependency updates. The UI also limits input and terminates slow jobs.
const markdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: false,
  typographer: false,
}).use(katex, {
  delimiters: "all",
  mathFence: true,
  output: "mathml",
  trust: false,
  throwOnError: false,
  maxExpand: 1000,
  maxSize: 20,
  logger: () => "ignore" as const,
});

// Never let viewing extracted text silently fetch external images.
const renderImage = markdown.renderer.rules.image!;
markdown.renderer.rules.image = (tokens, index, options, env, renderer) => {
  const src = String(tokens[index].attrGet("src") ?? "");
  if (/^data:image\/(?:png|gif|jpeg|webp);base64,/i.test(src))
    return renderImage(tokens, index, options, env, renderer);
  return markdown.utils.escapeHtml(tokens[index].content);
};

// OCR sometimes emits bare LaTeX environments outside math delimiters.
// Match complete blocks only, leaving fenced code and original text intact.
markdown.block.ruler.before("paragraph", "latex_environment", (state, start, end, silent) => {
  const line = state.src.slice(state.bMarks[start] + state.tShift[start], state.eMarks[start]);
  const name = line.match(/^\\begin\{(tabular|array|align\*?|equation\*?|gather\*?)\}/)?.[1];
  if (!name) return false;
  const closing = "\\end{" + name + "}";
  for (let i = start; i < end; i++) {
    const row = state.src.slice(state.bMarks[i], state.eMarks[i]).trimEnd();
    if (!row) break;
    if (!row.endsWith(closing)) continue;
    if (silent) return true;
    const token = state.push("math_block", "math", 0);
    token.map = [start, i + 1];
    const source = state.getLines(start, i + 1, state.blkIndent, false).trim();
    token.content = name === "tabular"
      ? source.replace("\\begin{tabular}", "\\begin{array}").replace(closing, "\\end{array}")
      : source;
    state.line = i + 1;
    return true;
  }
  return false;
});

self.onmessage = (event: MessageEvent<{ text: string }>) => {
  try {
    self.postMessage({ html: markdown.render(event.data.text) });
  } catch {
    self.postMessage({ error: true });
  }
};
