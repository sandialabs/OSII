import { useEffect, useMemo, useRef, useState } from "react";
import {
  Box,
  Button,
  Checkbox,
  FormControlLabel,
  IconButton,
  MenuItem,
  Stack,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from "@mui/material";
import { Add, Remove } from "@mui/icons-material";
import { usePdfThumbnail } from "../../../hooks/usePdfThumbnail";
import { getObjectSourceUrl } from "../../../api/source";
import {
  topicHoverText,
  topicLabel,
  type LabelField,
  type TopicDisplay,
} from "./presentation";
import {
  circleMembers,
  detailPointIds,
  labelSides,
  nearestPoint,
  mapPositions,
  type Position,
  type SelectionMode,
} from "./geometry";
import type { TopicViewProps } from "./viewTypes";
import type { TopicPoint } from "../types";

type Circle = Position & { radius: number };
type Drag = { start: Position; origin: Position; mode: SelectionMode };
export function EmbeddingMap({
  resetPreviewToken = 0,
  points,
  selectedId,
  relatedIds,
  selectedIds = new Set(),
  onSelect,
  onSelection,
  onPreview,
}: TopicViewProps) {
  const [display, setDisplay] = useState<TopicDisplay>(() => {
    try {
      const value = localStorage.getItem("osii-topic-display");
      return value === "filenames" || value === "thumbnails" ? value : "titles";
    } catch {
      return "titles";
    }
  });
  const [tool, setTool] = useState("pan");
  const [view, setView] = useState({ x: 0, y: 0, zoom: 1 });
  const [circle, setCircle] = useState<Circle | null>(null);
  const [preview, setPreview] = useState<Set<string>>(new Set());
  const [thumbnailSize, setThumbnailSize] = useState(64);
  const [radius, setRadius] = useState(80);
  const [showLabels, setShowLabels] = useState(points.length <= 100);
  const [labelField, setLabelField] = useState<LabelField>("auto");
  const drag = useRef<Drag | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [fontSize, setFontSize] = useState(16);
  useEffect(() => {
    const node = canvas.current;
    if (!node) return;
    // Keep labels readable as the 800-unit map shrinks to fit the panel.
    const observer = new ResizeObserver(([entry]) => {
      setFontSize(Math.max(14, Math.min(30, Math.round(12 * 800 / entry.contentRect.width))));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const [hovered, setHovered] = useState<string | null>(null);
  const positions = useMemo(() => mapPositions(points, view), [points, view]);
  const details = useMemo(() => {
    const ids = detailPointIds(
      positions,
      display === "thumbnails" ? thumbnailSize * 1.4 : 65,
    );
    if (selectedId) ids.add(selectedId);
    if (hovered) ids.add(hovered);
    return points.filter((point) => ids.has(point.file_id));
  }, [points, positions, display, thumbnailSize, selectedId, hovered]);
  const measure = useMemo(() => document.createElement("canvas").getContext("2d"), []);
  const labels = useMemo(() => {
    const ctx = measure;
    if (ctx) ctx.font = `${fontSize}px Arial`;
    const text = new Map<string, string>();
    const marks = details.map(point => {
      const id = point.file_id;
      const label = topicLabel(point, display, labelField);
      const limit = Math.floor((id === selectedId ? 420 : 320) / fontSize);
      const short = label.length > limit ? label.slice(0, limit) + "…" : label;
      text.set(id, short);
      const width = (ctx?.measureText(short).width ?? short.length * fontSize * 0.6) + 5;
      return { id, ...positions.get(id)!, width };
    });
    const sides = labelSides(marks, selectedId, fontSize, display === "thumbnails" ? thumbnailSize : 0);
    return { text, sides };
  }, [details, positions, display, labelField, selectedId, thumbnailSize, fontSize, measure]);
  useEffect(() => {
    const node = canvas.current;
    if (!node) return;
    const paint = () => {
      const ratio = window.devicePixelRatio || 1;
      node.width = 800 * ratio;
      node.height = 480 * ratio;
      const context = node.getContext("2d");
      if (!context) return;
      context.scale(ratio, ratio);
      for (const point of points) {
        const p = positions.get(point.file_id)!;
        if (p.x < -10 || p.x > 810 || p.y < -10 || p.y > 490) continue;
        context.beginPath();
        context.arc(
          p.x,
          p.y,
          selectedIds.has(point.file_id) ? 4 : 2.8,
          0,
          Math.PI * 2,
        );
        context.fillStyle = selectedIds.has(point.file_id)
          ? "#d97228"
          : preview.has(point.file_id) || relatedIds.has(point.file_id)
            ? "#00899e"
            : "#629caf";
        context.fill();
      }
    };
    const frame = requestAnimationFrame(paint);
    return () => cancelAnimationFrame(frame);
  }, [points, positions, selectedIds, relatedIds, preview]);
  useEffect(() => {
    setCircle(null);
    setPreview(new Set());
    drag.current = null;
  }, [resetPreviewToken]);
  const resetPreview = () => {
    setCircle(null);
    setPreview(new Set());
    onPreview?.([]);
  };
  const zoom = (factor: number) => {
    resetPreview();
    setView((v) => ({
      ...v,
      zoom: Math.min(64, Math.max(0.5, v.zoom * factor)),
    }));
  };
  const pointer = (event: React.PointerEvent<SVGSVGElement>): Position => {
    const transform = event.currentTarget.getScreenCTM();
    const value = transform
      ? new DOMPoint(event.clientX, event.clientY).matrixTransform(
          transform.inverse(),
        )
      : new DOMPoint();
    return { x: value.x, y: value.y };
  };
  const draw = (center: Position, r: number) => {
    const ids = circleMembers(positions, center, r);
    setCircle({ ...center, radius: r });
    setPreview(new Set(ids));
    // Dragging highlights dots only. Populate the file list once the circle is complete.
    if (tool === "nearby") onPreview?.(ids);
    return ids;
  };
  return (
    <Stack spacing={0.75} sx={{ minWidth: 0 }}>
      <Stack direction="row" gap={0.75} alignItems="center" flexWrap="wrap"
        sx={{ "& button": { textTransform: "none", fontWeight: 600 }, "& .MuiToggleButton-root": { py: 0.6 } }}>
        <ToggleButtonGroup
          size="small"
          exclusive
          color="secondary"
          value={tool}
          aria-label="Map interaction"
          onChange={(_, value) => {
            if (value) {
              setTool(value);
              resetPreview();
            }
          }}
        >
          <ToggleButton value="pan">Pan</ToggleButton>
          {onSelection && <ToggleButton value="circle">Circle select</ToggleButton>}
          <ToggleButton value="nearby">Preview nearby</ToggleButton>
        </ToggleButtonGroup>
        <TextField
          select size="small" value={display}
          SelectProps={{ inputProps: { "aria-label": "Map document display" } }}
          sx={{ minWidth: 128, "& .MuiSelect-select": { py: 0.75, fontSize: 14 } }}
          onChange={(event) => {
            const value = event.target.value as TopicDisplay;
            setDisplay(value);
            try {
              localStorage.setItem("osii-topic-display", value);
            } catch {
              /* Optional preference. */
            }
          }}
        >
          <MenuItem value="titles">Titles</MenuItem>
          <MenuItem value="filenames">Filenames</MenuItem>
          <MenuItem value="thumbnails">Thumbnails</MenuItem>
        </TextField>
        <Stack direction="row" sx={{ ml: "auto" }} alignItems="center">
          <IconButton size="small" onClick={() => zoom(1 / 1.4)} aria-label="Zoom out" disabled={view.zoom <= 0.5}>
            <Remove fontSize="small" />
          </IconButton>
          <Button size="small" color="secondary" aria-label="Reset view" title="Reset pan and zoom"
            onClick={() => {
              resetPreview();
              setView({ x: 0, y: 0, zoom: 1 });
            }}>
            Reset
          </Button>
          <IconButton size="small" onClick={() => zoom(1.4)} aria-label="Zoom in" disabled={view.zoom >= 64}>
            <Add fontSize="small" />
          </IconButton>
        </Stack>
      </Stack>
      <Typography variant="caption" color="text.secondary">
        {tool === "circle"
          ? "Drag around files to select them. Shift adds, Alt removes, Esc cancels."
          : tool === "nearby"
            ? "Choose a file to preview its neighbors before selecting them."
            : "Click a file to inspect it. Drag to pan or Shift-click to select."}
      </Typography>
      <Box
        sx={{
          position: "relative",
          background: "linear-gradient(145deg,#eff9fa,#f8fafc)",
          borderRadius: 2,
        }}
      >
        <canvas
          ref={canvas}
          aria-hidden="true"
          data-testid="topic-canvas"
          data-point-count={points.length}
          style={{
            position: "absolute",
            width: "100%",
            height: "100%",
            pointerEvents: "none",
          }}
        />
        <Box
          component="svg"
          viewBox="0 0 800 480"
          role="group"
          aria-label="Document embedding map"
          tabIndex={0}
          sx={{
            width: "100%",
            display: "block",
            position: "relative",
            borderRadius: 2,
            border: "1px solid",
            borderColor: "divider",
            touchAction: "none",
            cursor: tool === "circle" ? "crosshair" : tool === "pan" ? "grab" : "default",
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              drag.current = null;
              resetPreview();
            }
          }}
          onPointerDown={(event) => {
            if (
              event.button !== 0 ||
              tool === "nearby" ||
              (tool === "pan" &&
                (event.target as Element).closest('[role="button"]'))
            )
              return;
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            const start = pointer(event);
            drag.current = {
              start,
              origin: { x: view.x, y: view.y },
              mode: event.altKey
                ? "remove"
                : event.shiftKey
                  ? "add"
                  : "replace",
            };
            if (tool === "circle") draw(start, 0);
            else resetPreview();
          }}
          onPointerMove={(event) => {
            const active = drag.current;
            if (!active) {
              setHovered(nearestPoint(positions, pointer(event)));
              return;
            }
            const end = pointer(event);
            if (tool === "circle")
              draw(
                active.start,
                Math.hypot(end.x - active.start.x, end.y - active.start.y),
              );
            else
              setView((v) => ({
                ...v,
                x: active.origin.x + end.x - active.start.x,
                y: active.origin.y + end.y - active.start.y,
              }));
          }}
          onPointerUp={(event) => {
            const active = drag.current;
            if (!active) return;
            drag.current = null;
            if (
              tool === "pan" &&
              Math.hypot(
                pointer(event).x - active.start.x,
                pointer(event).y - active.start.y,
              ) < 4
            ) {
              const id = nearestPoint(positions, pointer(event));
              if (id)
                event.shiftKey ? onSelection?.([id], "add") : onSelect(id);
            }
            if (tool === "circle") {
              const end = pointer(event);
              const ids = draw(
                active.start,
                Math.hypot(end.x - active.start.x, end.y - active.start.y),
              );
              onSelection?.(ids, active.mode);
              resetPreview();
            }
            if (event.currentTarget.hasPointerCapture(event.pointerId))
              event.currentTarget.releasePointerCapture(event.pointerId);
          }}
          onClick={(event) => {
            if (
              tool !== "nearby" ||
              (event.target as Element).closest('[role="button"]')
            )
              return;
            const transform = event.currentTarget.getScreenCTM();
            if (!transform) return;
            const value = new DOMPoint(
              event.clientX,
              event.clientY,
            ).matrixTransform(transform.inverse());
            const id = nearestPoint(positions, value);
            if (id) draw(positions.get(id)!, radius);
          }}
          onPointerLeave={() => setHovered(null)}
          onPointerCancel={() => {
            drag.current = null;
            resetPreview();
          }}
        >
          {circle && (
            <circle
              data-testid="selection-circle"
              cx={circle.x}
              cy={circle.y}
              r={circle.radius}
              fill="#e47b3720"
              stroke="#c86520"
              strokeWidth="1.5"
              strokeDasharray="5 3"
              pointerEvents="none"
            />
          )}
          {details.map((point) => {
            const position = positions.get(point.file_id)!;
            return (
              <PointMark
                key={point.file_id}
                point={point}
                position={position}
                focused={point.file_id === selectedId}
                selected={selectedIds.has(point.file_id)}
                preview={preview.has(point.file_id)}
                related={relatedIds.has(point.file_id)}
                display={display}
                labelField={labelField}
                size={thumbnailSize}
                labelSide={labels.sides.get(point.file_id)}
                labelText={showLabels || point.file_id === selectedId ? labels.text.get(point.file_id) : undefined}
                fontSize={fontSize}
                choose={(add) => {
                  if (add) {
                    onSelection?.([point.file_id], "add");
                    return;
                  }
                  if (tool === "nearby") draw(position, radius);
                  else if (tool === "pan") onSelect(point.file_id);
                }}
              />
            );
          })}
        </Box>
      </Box>
      <Stack direction="row" gap={1.5} flexWrap="wrap" alignItems="center">
        <Typography variant="caption" color="text.secondary">
          <Box component="span" sx={{ color: "#d97228" }}>●</Box> Selected
        </Typography>
        <Typography variant="caption" color="text.secondary">
          <Box component="span" sx={{ color: "#00899e" }}>●</Box> Related or previewed
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ ml: "auto" }}>
          {Math.round(view.zoom * 100)}% zoom
        </Typography>
      </Stack>
      <Box component="details">
        <Typography component="summary" variant="body2" sx={{ cursor: "pointer" }}>
          Advanced map options
        </Typography>
        <Stack spacing={1.5} sx={{ pt: 1 }}>
          <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 155px), 1fr))", gap: 1 }}>
            <TextField
              size="small"
              type="number"
              label="Thumbnail size"
              value={thumbnailSize}
              inputProps={{ min: 36, max: 110 }}
              onChange={(e) =>
                setThumbnailSize(
                  Math.max(36, Math.min(110, Number(e.target.value) || 64)),
                )
              }
            />
            <TextField
              size="small"
              type="number"
              label="Nearby preview radius"
              value={radius}
              inputProps={{ min: 20, max: 240 }}
              onChange={(e) =>
                setRadius(
                  Math.max(20, Math.min(240, Number(e.target.value) || 80)),
                )
              }
            />
            <TextField
              size="small"
              select
              label="Metadata label field"
              value={labelField}
              onChange={(e) => setLabelField(e.target.value as LabelField)}
            >
              {(
                [
                  "auto",
                  "descriptive_title",
                  "title",
                  "author",
                  "date",
                  "agency",
                  "document_type",
                ] as const
              ).map((value) => (
                <MenuItem key={value} value={value}>
                  {value === "auto"
                    ? "Best available title"
                    : value.replace(/_/g, " ")}
                </MenuItem>
              ))}
            </TextField>
          </Box>
          <FormControlLabel
            control={
              <Checkbox
                checked={showLabels}
                onChange={(e) => setShowLabels(e.target.checked)}
              />
            }
            label="Show map labels"
          />
          <Typography variant="caption">
            Every dot is a file. Zoom in to see more labels or thumbnail previews.
            Changing the display does not change which files are selected.
          </Typography>
        </Stack>
      </Box>
    </Stack>
  );
}

function PointMark({
  point,
  position: { x, y },
  focused,
  selected,
  preview,
  related,
  display,
  labelField,
  size,
  labelSide,
  labelText,
  fontSize,
  choose,
}: {
  point: TopicPoint;
  position: Position;
  focused: boolean;
  selected: boolean;
  preview: boolean;
  related: boolean;
  display: TopicDisplay;
  labelField: LabelField;
  size: number;
  labelSide?: "start" | "end";
  labelText?: string;
  fontSize: number;
  choose: (add: boolean) => void;
}) {
  const ref = useRef<SVGGElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node || display !== "thumbnails") return;
    const observer = new IntersectionObserver(
      (entries) => setVisible(entries.some((entry) => entry.isIntersecting)),
      { rootMargin: "100px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [display]);
  const isPdf =
    point.media_type === "application/pdf" || /\.pdf$/i.test(point.filename);
  const isImage =
    point.media_type?.startsWith("image/") ||
    /\.(png|jpe?g|webp|gif)$/i.test(point.filename);
  const enabled = display === "thumbnails" && visible;
  const source = getObjectSourceUrl(point.file_id);
  const { thumbnailUrl, isLoading, error } = usePdfThumbnail(
    enabled && isPdf ? source : null,
    enabled && isPdf,
  );
  const image = enabled ? thumbnailUrl || (isImage ? source : null) : null;
  const color = selected
    ? "#d97228"
    : preview || related
      ? "#00899e"
      : "#629caf";
  const label = topicLabel(point, display, labelField);
  const thumbnail = display === "thumbnails";
  return (
    <Tooltip
      title={
        <span style={{ whiteSpace: "pre-line" }}>
          {topicHoverText(point)}
          {error
            ? "\nPreview unavailable; open the document to inspect the source."
            : ""}
        </span>
      }
      arrow
      enterDelay={250}
    >
      <g
        ref={ref}
        role="button"
        tabIndex={0}
        aria-label={`Explore ${label}`}
        aria-pressed={focused}
        data-file-id={point.file_id}
        data-selected={selected ? "true" : "false"}
        onClick={(e) => choose(e.shiftKey)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            e.stopPropagation();
            choose(e.shiftKey);
          }
        }}
        style={{ cursor: "pointer" }}
      >
        {thumbnail ? (
          <>
            <rect
              x={x - size / 2}
              y={y - size * 0.65}
              width={size}
              height={size * 1.3}
              rx="3"
              fill="white"
              stroke={focused ? "#7c3510" : color}
              strokeWidth={selected || focused ? 3 : 1.5}
            />
            {image ? (
              <image
                href={image}
                x={x - size / 2 + 2}
                y={y - size * 0.65 + 2}
                width={size - 4}
                height={size * 1.3 - 4}
                preserveAspectRatio="xMidYMid meet"
              />
            ) : (
              <text x={x} y={y} textAnchor="middle" fontSize="9" fill="#64748b">
                {isLoading
                  ? "Loading…"
                  : error
                    ? "No preview"
                    : isPdf
                      ? "PDF"
                      : "File"}
              </text>
            )}
          </>
        ) : (
          <circle
            cx={x}
            cy={y}
            r={focused ? 10 : selected || preview || related ? 7 : 5.5}
            fill={color}
            stroke={focused ? "#7c3510" : "white"}
            strokeWidth={focused ? 2 : 1.5}
          />
        )}
        {labelText && labelSide && (
          <text
            x={x + (labelSide === "end" ? -1 : 1) * (thumbnail ? size / 2 + 5 : 14)}
            textAnchor={labelSide}
            y={y + fontSize * 0.34}
            fontSize={fontSize}
            fontFamily="Arial, sans-serif"
            fill="#263442"
            paintOrder="stroke"
            stroke="white"
            strokeWidth="3"
          >
            {labelText}
          </text>
        )}
      </g>
    </Tooltip>
  );
}
