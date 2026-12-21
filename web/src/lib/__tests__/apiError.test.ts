import { describe, expect, it } from "vitest";
import { apiErrorMessage } from "../apiError";

describe("apiErrorMessage", () => {
  it("returns a plain detail string", () => {
    const err = new Error('HTTP 409: {"detail":"Username \'Bob\' is already taken"}');
    expect(apiErrorMessage(err, "fallback")).toBe("Username 'Bob' is already taken");
  });

  it("returns FastAPI validation messages without the Value error prefix", () => {
    const body = JSON.stringify({
      detail: [
        {
          type: "value_error",
          loc: ["body", "name"],
          msg: "Value error, Username cannot contain < >. Use letters, numbers, spaces and . - _ ' & ( ) , ! + /",
        },
      ],
    });
    expect(apiErrorMessage(new Error(`HTTP 422: ${body}`), "fallback")).toBe(
      "Username cannot contain < >. Use letters, numbers, spaces and . - _ ' & ( ) , ! + /"
    );
  });

  it("falls back to the error text when the body is not JSON", () => {
    expect(apiErrorMessage(new Error("HTTP 502: Bad Gateway"), "fallback")).toBe("HTTP 502: Bad Gateway");
  });

  it("uses the fallback for anything that is not an Error", () => {
    expect(apiErrorMessage("nope", "fallback")).toBe("fallback");
  });
});
