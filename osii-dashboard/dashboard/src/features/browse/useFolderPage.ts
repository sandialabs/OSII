import { useEffect } from "react";
import { useListField } from "../../components/ListHistory";
import { useInfiniteQuery } from "@tanstack/react-query";
import { browseCatalog, type BrowseSort } from "../../api/catalogBrowse";

export type FolderOptions = { libraryId?: string; sort: BrowseSort; includeSystem: boolean };

export function useFolderPage(path: string, options: FolderOptions, filter = "", enabled = true) {
  const query = filter.trim();
  const queryKey = ["catalog-browse", options.libraryId ?? "", path, query, options.sort, options.includeSystem];
  const pages = useInfiniteQuery({
    queryKey,
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => browseCatalog(path, { ...options, query, offset: pageParam, signal }),
    getNextPageParam: (last, _, offset) => last.has_more && last.items.length ? offset + last.items.length : undefined,
    enabled, gcTime: 30_000,
  });
  const { data, fetchNextPage, hasNextPage, isFetching, isError } = pages;
  // The 30 second cache can expire while a document is open. Replay only
  // pages that were visible in this particular folder, filter and order.
  const count = data?.pages.length ?? 0;
  const savedCount = useListField(enabled && count > 0 ? JSON.stringify(queryKey) : undefined, count);
  const restoring = enabled && count < (savedCount ?? 0) && hasNextPage && !isError;
  useEffect(() => {
    if (restoring && !isFetching) void fetchNextPage({ cancelRefetch: false });
  }, [restoring, isFetching, fetchNextPage, count]);
  if (!data) return { ...pages, data: undefined, more: undefined };
  const items = data.pages.flatMap(page => page.items);
  return {
    ...pages, data: { ...data.pages[0], items },
    more: pages.hasNextPage && {
      cursor: items.length, load: () => void pages.fetchNextPage(), busy: isFetching || restoring, failed: pages.isFetchNextPageError,
    },
  };
}
