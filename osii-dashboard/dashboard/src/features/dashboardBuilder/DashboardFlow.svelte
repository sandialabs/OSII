<script lang="ts">
  import { Background, Controls, SvelteFlow, type Edge, type Node } from "@xyflow/svelte";
  import "@xyflow/svelte/dist/style.css";

  let { nodes, edges, select, connect }: {
    nodes: Node[];
    edges: Edge[];
    select: (id: string) => void;
    connect: (source: string, target: string) => void;
  } = $props();

  let positions = $state<Record<string, { x: number; y: number }>>({});
  const graphNodes = $derived(nodes.map(node => ({ ...node, position: positions[node.id] ?? node.position })));
</script>

<div class="flow">
  <SvelteFlow nodes={graphNodes} {edges} fitView fitViewOptions={{ maxZoom: 1.2 }}
    nodesConnectable edgesReconnectable={false}
    onnodeclick={({ node }) => select(node.id)}
    onnodedragstop={({ targetNode }) => { if (targetNode) positions[targetNode.id] = targetNode.position; }}
    onconnect={({ source, target }) => { if (source && target) connect(source, target); }}
    proOptions={{ hideAttribution: true }}>
    <Background />
    <Controls showLock={false} />
  </SvelteFlow>
</div>

<style>
  .flow {
    height: 245px;
    --xy-background-color-default: #f7fafb;
    --xy-node-border-default: 1px solid #86a9b8;
    --xy-node-border-radius-default: 7px;
    --xy-node-color-default: #153348;
  }
</style>
