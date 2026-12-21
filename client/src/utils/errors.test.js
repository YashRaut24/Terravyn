import { AxiosError } from "axios";
import { describe, expect, it } from "vitest";

import { getErrorMessage } from "./errors";

describe("getErrorMessage", () => {
  it("extracts string detail from Axios error response", () => {
    const err = new AxiosError(
      "Request failed",
      "ERR_BAD_REQUEST",
      {},
      {},
      {
        status: 400,
        data: { detail: "Region list cannot contain duplicates." },
      }
    );
    expect(getErrorMessage(err)).toBe("Region list cannot contain duplicates.");
  });

  it("extracts first FastAPI validation msg from array detail", () => {
    const err = new AxiosError(
      "Unprocessable",
      "ERR_BAD_REQUEST",
      {},
      {},
      {
        status: 422,
        data: { detail: [{ msg: "Field required", loc: ["body", "product"] }] },
      }
    );
    expect(getErrorMessage(err)).toBe("Field required");
  });

  it("returns friendly message for ERR_NETWORK", () => {
    const err = new AxiosError("Network Error", "ERR_NETWORK");
    expect(getErrorMessage(err)).toBe("Unable to reach the Terravyn API server.");
  });

  it("handles standard Error instances and unknown fallbacks", () => {
    expect(getErrorMessage(new Error("Custom error"))).toBe("Custom error");
    expect(getErrorMessage(null, "Default fallback")).toBe("Default fallback");
  });
});
