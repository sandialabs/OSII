import { alpha, Box, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import Check from "@mui/icons-material/Check";
import type { LibraryStyle } from "../../api/libraries";

const emojiOptions = [
  ["📚", "Books"], ["🗂️", "Folders"], ["📝", "Notes"], ["📰", "Newspaper"], ["💼", "Briefcase"],
  ["🏠", "Home"], ["🏛️", "Museum"], ["🎓", "Education"], ["🔬", "Microscope"], ["🔭", "Telescope"],
  ["🌎", "Earth"], ["🧭", "Compass"], ["🌱", "Plant"], ["💡", "Idea"], ["📷", "Camera"],
  ["🎨", "Art"], ["⚙️", "Gear"], ["🚀", "Rocket"], ["⭐", "Star"], ["❤️", "Heart"],
];
const colors = [
  ["#007481", "Teal"], ["#2864B9", "Blue"], ["#7046B1", "Violet"], ["#AD3975", "Berry"],
  ["#BF4336", "Red"], ["#AE6111", "Amber"], ["#27764C", "Green"], ["#495369", "Slate"],
];
export const defaultStyle = { emoji: emojiOptions[0][0], color: colors[0][0] };

export function LibraryMark({ library, size = 40 }: { library: Partial<LibraryStyle>; size?: number }) {
  const color = library.color ?? defaultStyle.color;
  return <Box component="span" aria-hidden="true" sx={{ width: size, height: size, flexShrink: 0,
    display: "inline-grid", placeItems: "center", fontSize: size * .56, lineHeight: 1, borderRadius: 2,
    bgcolor: alpha(color, .12), border: "1px solid", borderColor: alpha(color, .4) }}>
    {library.emoji ?? defaultStyle.emoji}
  </Box>;
}

export function LibraryStylePicker({ value, onChange }: { value: LibraryStyle; onChange: (style: LibraryStyle) => void }) {
  return <Stack spacing={1}>
    <Typography variant="body2" fontWeight={650}>Emoji</Typography>
    <Box role="group" aria-label="Library emoji" sx={{ display: "grid", gridTemplateColumns: { xs: "repeat(5, 1fr)", sm: "repeat(10, 1fr)" }, gap: .5 }}>
      {emojiOptions.map(([emoji, name]) => <IconButton key={emoji} aria-label={name} aria-pressed={value.emoji === emoji}
        onClick={() => onChange({ ...value, emoji })} sx={{ height: 40, color: "text.primary", fontSize: 21, borderRadius: 1.5,
          "&[aria-pressed=true]": { bgcolor: alpha(value.color, .13), boxShadow: "inset 0 0 0 2px currentColor", color: "secondary.main" } }}>
        {emoji}
      </IconButton>)}
    </Box>
    <AccentPicker value={value.color} onChange={color => onChange({ ...value, color })} />
  </Stack>;
}

export function AccentPicker({ value, onChange }: { value: string; onChange: (color: string) => void }) {
  const hex = /^#[a-f0-9]{6}$/i.test(value) ? value.toUpperCase() : "#6850A4";
  return <Stack spacing={1}>
    <Typography variant="body2" fontWeight={650}>Accent color</Typography>
    <Stack direction="row" flexWrap="wrap" gap={1} role="group" aria-label="Accent color">
      {colors.map(([color, name]) => <Tooltip key={color} title={name}>
        <IconButton aria-label={name} aria-pressed={hex === color} onClick={() => onChange(color)}
          sx={{ width: 34, height: 34, color: "white", bgcolor: color, "&:hover": { bgcolor: color, outline: "2px solid #a6bbca" } }}>
          {hex === color && <Check fontSize="small" />}
        </IconButton>
      </Tooltip>)}
      <Tooltip title="Custom color"><Box component="input" type="color" aria-label="Custom color" value={hex}
        onChange={event => onChange(event.target.value.toUpperCase())}
        sx={{ width: 36, height: 34, border: "1px solid", borderColor: "divider", borderRadius: 1, cursor: "pointer", bgcolor: "white" }} /></Tooltip>
    </Stack>
  </Stack>;
}
