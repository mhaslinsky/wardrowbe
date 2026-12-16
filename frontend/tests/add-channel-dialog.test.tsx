import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AddChannelDialog } from "@/components/notifications/add-channel-dialog";
import { secretSelector } from "@/lib/posthog";

const defaults = vi.hoisted(() => ({
  data: undefined as { server: string; has_token: boolean } | undefined,
}));

vi.mock("@/lib/hooks/use-notifications", () => ({
  useNtfyDefaults: () => ({ data: defaults.data }),
}));

function openDialog() {
  render(<AddChannelDialog onAdd={vi.fn()} isLoading={false} />);
  fireEvent.click(screen.getByText("channels.addChannel"));
}

describe("AddChannelDialog ntfy defaults", () => {
  beforeEach(() => {
    defaults.data = undefined;
  });

  it("prefills only the server, never a token", () => {
    defaults.data = { server: "https://ntfy.example.com", has_token: true };
    openDialog();

    expect((document.getElementById("server") as HTMLInputElement).value).toBe(
      "https://ntfy.example.com",
    );
    expect((document.getElementById("token") as HTMLInputElement).value).toBe(
      "",
    );
  });

  it("says the server token is used when the operator configured one", () => {
    defaults.data = { server: "https://ntfy.example.com/", has_token: true };
    openDialog();
    fireEvent.change(document.getElementById("server")!, {
      target: { value: "https://ntfy.example.com" },
    });

    expect(
      screen.getByText("channels.helpers.accessTokenServerDefault"),
    ).toBeTruthy();
  });

  it.each([
    [
      "no operator token",
      { server: "https://ntfy.example.com", has_token: false },
      undefined,
    ],
    [
      "another server",
      { server: "https://ntfy.example.com", has_token: true },
      "https://other.example.com",
    ],
  ])("keeps the generic token hint for %s", (_name, data, server) => {
    defaults.data = data;
    openDialog();
    if (server) {
      fireEvent.change(document.getElementById("server")!, {
        target: { value: server },
      });
    }

    expect(
      screen.getByText("channels.helpers.accessTokenOptional"),
    ).toBeTruthy();
    expect(
      screen.queryByText("channels.helpers.accessTokenServerDefault"),
    ).toBeNull();
  });

  it("keeps the generic hint once a token is typed", () => {
    defaults.data = { server: "https://ntfy.example.com", has_token: true };
    openDialog();
    fireEvent.change(document.getElementById("token")!, {
      target: { value: "tk_mine" },
    });

    expect(
      screen.queryByText("channels.helpers.accessTokenServerDefault"),
    ).toBeNull();
  });
});

describe("AddChannelDialog keeps credentials out of session replay", () => {
  it("marks the ntfy access token as a secret", () => {
    openDialog();
    expect(document.getElementById("token")!.matches(secretSelector)).toBe(true);
  });

  it("marks the ntfy server URL as a secret", () => {
    openDialog();
    expect(document.getElementById("server")!.matches(secretSelector)).toBe(true);
  });

  it("marks the ntfy topic as a secret", () => {
    openDialog();
    expect(document.getElementById("topic")!.matches(secretSelector)).toBe(true);
  });

  it("marks the Mattermost webhook URL as a secret", async () => {
    const original = Object.getOwnPropertyDescriptor(Element.prototype, "scrollIntoView");
    Object.defineProperty(Element.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
    try {
      openDialog();
      fireEvent.keyDown(screen.getByRole("combobox"), { key: "ArrowDown" });
      fireEvent.click(await screen.findByRole("option", { name: "channels.types.mattermost" }));
      expect(document.getElementById("webhook")!.matches(secretSelector)).toBe(true);
    } finally {
      if (original) Object.defineProperty(Element.prototype, "scrollIntoView", original);
      else Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    }
  });
});
