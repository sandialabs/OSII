import type { ReactNode } from "react";
import { alpha, Box, getContrastRatio, Link, Stack, Typography } from "@mui/material";
import { ChevronRight, CollectionsBookmarkOutlined } from "@mui/icons-material";
import { useQuery } from "@tanstack/react-query";
import { Link as RouterLink, useLocation } from "react-router-dom";
import { librariesKey, listLibraries } from "../../../api/libraries";
import type { CollectionResource } from "../../../api/types";
import { buildCollectionRoute } from "../../../utils/routes";
import { LibraryMark } from "../../library/LibraryStyle";

export function CollectionHeader({ collection, section, actions, children }: {
  collection?: CollectionResource;
  section?: string;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const { state } = useLocation();
  const libraries = useQuery({ queryKey: librariesKey, queryFn: listLibraries, staleTime: Infinity });
  const library = libraries.data?.items.find(item => item.id === libraries.data?.active);
  const count = collection?.document_count;
  const title = section ?? collection?.name ?? "Collections";
  // Earlier collections could use named colors. Keep those on the border,
  // and use a known contrast for the badge when we can't measure the color.
  const accent = collection?.color && /^#[\da-f]{6}$/i.test(collection.color) ? collection.color : "#6850A4";
  const lightAccent = getContrastRatio(accent, "#fff") < 4.5;

  return <Stack component="header" gap={0.5} sx={{
    px: 1.5, py: 1, bgcolor: alpha(accent, .08), borderRadius: 1.5,
    borderLeft: "4px solid", borderLeftColor: collection?.color || accent,
  }}>
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
      <Stack component="nav" aria-label="Breadcrumbs" sx={{ flex: "1 1 320px", minWidth: 0 }} gap={0.25}>
        <Stack direction="row" gap={0.5} alignItems="center" flexWrap="wrap"
          sx={{ typography: "body2", color: "text.secondary", overflowWrap: "anywhere" }}>
          {library && <Link component={RouterLink} color="inherit" underline="hover" to="/files"
            title="View library files" sx={{ display: "inline-flex", gap: 0.5, alignItems: "center", minWidth: 0 }}>
            <LibraryMark library={library} size={20} />
            {library.name}
          </Link>}
          {collection && <>
            {library && <ChevronRight sx={{ fontSize: 16 }} />}
            <Link component={RouterLink} color="inherit" underline="hover" to="/collections"
              state={{ returnList: state?.overview }}>Collections</Link>
          </>}
          {collection && section && <>
            <ChevronRight sx={{ fontSize: 16 }} />
            <Link component={RouterLink} color="inherit" underline="hover" to={buildCollectionRoute(collection.id)}>
              {collection.name}
            </Link>
          </>}
        </Stack>
        <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
          <CollectionsBookmarkOutlined sx={{ fontSize: 26, color: lightAccent ? "text.primary" : accent }} />
          <Typography component="h1" aria-current="page" sx={{
            fontSize: { xs: "1.35rem", sm: "1.65rem" }, fontWeight: 750, lineHeight: 1.2,
            letterSpacing: "-.02em", color: "#1e293b", overflowWrap: "anywhere",
          }}>{title}</Typography>
          {collection && !section && <Box component="span" sx={{
            fontSize: ".7rem", fontWeight: 700, letterSpacing: ".05em", textTransform: "uppercase",
            px: 0.85, py: 0.3, borderRadius: 0.75, bgcolor: accent, color: lightAccent ? "black" : "white",
          }}>Collection</Box>}
          {count != null && <Typography variant="body2" color="text.secondary" noWrap>
            {count.toLocaleString()} {count === 1 ? "file" : "files"}
          </Typography>}
        </Stack>
      </Stack>
      {actions}
    </Stack>
    {children}
  </Stack>;
}
