import { Link } from "react-router-dom";
import type { ReactNode } from "react";
import {
  AppBar,
  Box,
  IconButton,
  Stack,
  Toolbar,
  Typography,
} from "@mui/material";
import SettingsOutlined from "@mui/icons-material/SettingsOutlined";
import MenuOutlined from "@mui/icons-material/MenuOutlined";

export function HeaderBar({
  actions,
  onOpenNavigation,
  navigationExpanded,
  compact = false,
}: {
  actions?: ReactNode;
  onOpenNavigation?: () => void;
  navigationExpanded?: boolean;
  compact?: boolean;
}) {
  const showOptions = (window as Window & { osiiDesktop?: { showOptions?: () => Promise<void> } })
    .osiiDesktop?.showOptions;
  return (
    <AppBar
      position="sticky"
      elevation={0}
      sx={{
        borderBottom: "1px solid rgba(255,255,255,0.10)",
        background: "linear-gradient(90deg, #00415d 0%, #33bdd9 100%)",
        color: "#ffffff",
        zIndex: (theme) => theme.zIndex.drawer - 1,
      }}
    >
      <Toolbar
        sx={{
          minHeight: compact ? "46px !important" : "75px !important",
          px: compact ? 1.5 : 2.5,
          gap: compact ? 1 : 1.5,
          flexWrap: { xs: "wrap", sm: "nowrap" },
          py: compact ? 0 : { xs: 1, sm: 0 },
        }}
      >
        {onOpenNavigation && (
          <IconButton
            color="inherit"
            aria-label="Toggle navigation"
            aria-expanded={navigationExpanded}
            onClick={onOpenNavigation}
          >
            <MenuOutlined />
          </IconButton>
        )}
        <Box component="img" src="/corp-logo.png" alt="OSII magnifying glass"
          sx={{ width: compact ? 30 : 44, height: compact ? 30 : 44, flexShrink: 0 }} />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography component={Link} to="/"
            sx={{ textDecoration: "none",
              color: "#ffffff",
              fontWeight: 700,
              fontSize: compact ? "1.05rem" : { xs: "1.35rem", sm: "1.7rem" },
              lineHeight: 1.2,
            }}
          >
            OSII Workbench
          </Typography>
          {!compact && <Typography
            sx={{
              color: "rgba(255,255,255,0.90)",
              fontSize: "0.9rem",
              lineHeight: 1.25,
              mt: 0.25,
            }}
          >
            Grounded browsing, search, and AI-assisted analysis
          </Typography>}
        </Box>
        {showOptions && (
          <IconButton color="inherit" aria-label="Desktop options" onClick={() => void showOptions()}>
            <SettingsOutlined />
          </IconButton>
        )}
        {actions && (
          <Stack direction="row" spacing={0.5} sx={{ width: { xs: "100%", sm: "auto" }, justifyContent: "flex-end" }}>
            {actions}
          </Stack>
        )}
      </Toolbar>
    </AppBar>
  );
}
