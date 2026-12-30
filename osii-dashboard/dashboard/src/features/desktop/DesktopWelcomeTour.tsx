import { useState } from "react";
import { Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Typography } from "@mui/material";
import MoveToInboxOutlined from "@mui/icons-material/MoveToInboxOutlined";
import ManageSearchOutlined from "@mui/icons-material/ManageSearchOutlined";
import AutoStoriesOutlined from "@mui/icons-material/AutoStoriesOutlined";
import { Link } from "react-router-dom";

const steps = [
  {
    title: "Start with a few documents",
    icon: MoveToInboxOutlined,
    description: "Use Intake to read PDFs, Office files, and images. Built-in OCR reads scanned pages. Your originals stay in the folder you chose.",
  },
  {
    title: "Find and organize what matters",
    icon: ManageSearchOutlined,
    description: "Once your files are processed, search by keyword or meaning, even offline. Send matches to Collection Builder to save a group you can use again.",
  },
  {
    title: "Work with what you find",
    icon: AutoStoriesOutlined,
    description: "Use Chat to find answers in your saved text. Explore the Toolbox for summaries, wikis, and reports. Connect a language model for generated answers and research reports.",
  },
];

export function DesktopWelcomeTour({ onClose }: { onClose: () => void }) {
  const [index, setIndex] = useState(0);
  const { title, icon: Icon, description } = steps[index];
  const last = index === steps.length - 1;

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" aria-labelledby="desktop-welcome-tour-title">
      <DialogTitle id="desktop-welcome-tour-title" sx={{ pb: 1 }}>Welcome to OSII</DialogTitle>
      <DialogContent>
        <Stack spacing={1.5} sx={{ pt: 1 }}>
          <Stack direction="row" spacing={1.5} alignItems="center">
            <Box sx={{ display: "grid", placeItems: "center", width: 44, height: 44, flexShrink: 0,
              borderRadius: 2, bgcolor: "action.hover", color: "secondary.main" }}>
              <Icon />
            </Box>
            <Box aria-live="polite" aria-atomic="true">
              <Typography variant="caption" color="text.secondary">{index + 1} of {steps.length}</Typography>
              <Typography component="h2" variant="h6" fontWeight={700}>{title}</Typography>
            </Box>
          </Stack>
          <Typography>{description}</Typography>
          {last && <Button component={Link} to="/intake" color="secondary" onClick={onClose} sx={{ alignSelf: "start" }}>
            Open model setup
          </Button>}
        </Stack>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, flexWrap: "wrap" }}>
        <Button color="secondary" onClick={onClose} sx={{ mr: "auto" }}>{last ? "Done" : "Skip tour"}</Button>
        {index > 0 && <Button color="secondary" onClick={() => setIndex(index - 1)}>Back</Button>}
        {last ? <Button component={Link} to="/intake/advanced" variant="contained" onClick={onClose}>
          Add documents offline
        </Button> : <Button variant="contained" onClick={() => setIndex(index + 1)}>Next</Button>}
      </DialogActions>
    </Dialog>
  );
}
