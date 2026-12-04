// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import AnswerText from "./AnswerText";

afterEach(cleanup);

const CITATIONS = [{ path: "a.py", start_line: 12, end_line: 20, chunk_id: 7 }];

it("opens the chunk when a verified citation is clicked", () => {
  const onOpen = vi.fn();
  render(<AnswerText answer="See [a.py:L12-L20] now" citations={CITATIONS} onOpen={onOpen} />);
  fireEvent.click(screen.getByRole("button", { name: "[a.py:L12-L20]" }));
  expect(onOpen).toHaveBeenCalledWith(7, 12, 20);
});

it("renders a citation without a stored chunk as non-clickable text", () => {
  render(<AnswerText answer="See [b.py:L1-L2]" citations={CITATIONS} onOpen={() => {}} />);
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.getByText("[b.py:L1-L2]")).toBeTruthy();
});

it("shows markup from the answer as plain text instead of rendering it", () => {
  const { container } = render(
    <AnswerText answer={"<img src=x onerror=alert(1)>"} citations={[]} onOpen={() => {}} />,
  );
  expect(container.querySelector("img")).toBeNull();
  expect(container.textContent).toContain("<img src=x");
});