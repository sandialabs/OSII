import { Box } from "@mui/material";
import type { Edge, Node } from "@xyflow/svelte";
import { useEffect, useRef } from "react";
import { mount, unmount } from "svelte";
import DashboardFlow from "./DashboardFlow.svelte";
import { tableInput, type Card } from "./dashboard";

export function Flowchart({ cards, onConnect }: {
  cards: Card[];
  onConnect: (source: string, target: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!container.current) return;
    const nodes: Node[] = cards.map((card, index) => ({
      id: card.id,
      type: card.tool.kind === "extract" ? "input" : card.tool.kind === "summarize" ? "output" : "default",
      data: { label: card.tool.title },
      position: { x: index * 185, y: 30 },
    }));
    const edges: Edge[] = cards.flatMap((card, index) => {
      if (card.tool.kind === "extract") return [];
      const source = tableInput(card, cards.slice(0, index)).cardId;
      return source ? [{ id: `${source}-${card.id}`, source, target: card.id }] : [];
    });
    const view = mount(DashboardFlow, { target: container.current, props: { nodes, edges,
      select: (id: string) => {
        const card = document.getElementById(`dashboard-card-${id}`);
        card?.focus({ preventScroll: true });
        card?.scrollIntoView({ block: "nearest" });
      }, connect: onConnect } });
    return () => { void unmount(view); };
  }, [cards, onConnect]);
  return <Box ref={container} aria-label="Dashboard flowchart" sx={{ overflow: "hidden" }} />;
}
