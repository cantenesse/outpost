import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { ChatPage } from "./ChatPage";
import { PROMPT } from "./Composer";
import { CHAT_OFF, DOWN, PRINTER, bodyOf, history, message, reply, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderPage() {
  render(
    <MemoryRouter>
      <ChatPage />
    </MemoryRouter>,
  );
}

const QUESTION = message({ author: "chris", kind: "question", text: "what is down?" });
const ANSWER = message({
  text: "Office printer is down.",
  sources: [
    { label: "the record for Office printer", link: `/devices/${PRINTER}` },
    { label: "the 7:01 PM check of 24 devices", link: "/activity?kind=monitor" },
  ],
});

it("shows the history with the Down alert's actions as a full page", async () => {
  stubFetch(history([DOWN]));
  renderPage();

  expect(await screen.findByRole("button", { name: "Mute 1 hour" })).toBeTruthy();
  expect(screen.getByRole("main", { name: "Chat" })).toBeTruthy();
});

it("sends a question and shows the answer with the records it came from", async () => {
  let messages: unknown[] = [DOWN];
  const fetchMock = stubFetch((url, init) => {
    if (url !== "/api/v1/chat/messages") return undefined;
    if (init?.method === "POST") {
      messages = [DOWN, QUESTION, ANSWER];
      return reply(200, { messages: [QUESTION, ANSWER] });
    }
    return reply(200, { messages });
  });
  renderPage();

  fireEvent.change(await screen.findByLabelText(PROMPT), { target: { value: "what is down?" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(await screen.findByText("Office printer is down.")).toBeTruthy();
  expect(screen.getByText(/From:/)).toBeTruthy();
  expect(screen.getByText(/^You, /)).toBeTruthy();
  expect(screen.getByRole("link", { name: "the record for Office printer" }).getAttribute("href")).toBe(
    `/devices/${PRINTER}`,
  );
  expect(bodyOf(fetchMock, "/api/v1/chat/messages")).toEqual({ text: "what is down?" });
  await waitFor(() => expect((screen.getByLabelText(PROMPT) as HTMLInputElement).value).toBe(""));
});

it("says so when the model cannot be reached, and keeps the question", async () => {
  stubFetch(history([DOWN]), (url, init) =>
    url === "/api/v1/chat/messages" && init?.method === "POST"
      ? reply(503, { detail: "Chat is unavailable: the chat model could not be reached. Everything else works." })
      : undefined,
  );
  renderPage();

  fireEvent.change(await screen.findByLabelText(PROMPT), { target: { value: "what is down?" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect((await screen.findByRole("alert")).textContent).toMatch(/could not be reached/);
  expect((screen.getByLabelText(PROMPT) as HTMLInputElement).value).toBe("what is down?");
});

it("says chat is off and offers no composer when it is", async () => {
  stubFetch(() => CHAT_OFF);
  renderPage();

  expect(await screen.findByText(/Chat is off\./)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe("/settings");
  expect(screen.queryByLabelText(PROMPT)).toBeNull();
});
