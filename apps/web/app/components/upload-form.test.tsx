import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { listDocuments, uploadDocument } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { UploadForm } from "./upload-form";

vi.mock("@/lib/api", () => ({
  listDocuments: vi.fn().mockResolvedValue([]),
  uploadDocument: vi.fn().mockResolvedValue({}),
}));

function DocumentList() {
  useQuery({ queryKey: queryKeys.documents("p1"), queryFn: () => listDocuments("p1") });
  return null;
}

test("an upload refetches the document list", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000 } } });
  const { container } = render(
    <QueryClientProvider client={client}>
      <DocumentList />
      <UploadForm projectId="p1" />
    </QueryClientProvider>
  );
  await waitFor(() => expect(listDocuments).toHaveBeenCalledTimes(1));

  const file = new File(["x"], "book.pdf");
  fireEvent.change(container.querySelector("input[type=file]")!, { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Upload" }));

  await waitFor(() => expect(listDocuments).toHaveBeenCalledTimes(2));
  expect(uploadDocument).toHaveBeenCalledWith("p1", file);
});
