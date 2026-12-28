import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { AuthProvider } from "../context/AuthContext";
import { RouterProvider } from "../router/Router";
import { ForgotPasswordPage } from "./ForgotPasswordPage/ForgotPasswordPage";
import { LoginPage } from "./LoginPage/LoginPage";
import { SignupPage } from "./SignupPage/SignupPage";

function wrap(ui) {
  vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
  vi.spyOn(api, "getCurrentUser").mockRejectedValue({ response: { status: 401 } });
  return render(
    <AuthProvider>
      <RouterProvider>{ui}</RouterProvider>
    </AuthProvider>
  );
}

describe("Dedicated Auth Pages", () => {
  it("renders LoginPage with links to signup and forgot-password", () => {
    wrap(<LoginPage onAuthenticated={vi.fn()} />);
    expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      "/signup"
    );
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute(
      "href",
      "/forgot-password"
    );
  });

  it("renders SignupPage in register mode with link back to login", () => {
    wrap(<SignupPage onAuthenticated={vi.fn()} />);
    expect(screen.getByText("Create Your Account")).toBeInTheDocument();
    expect(screen.getByLabelText("Full Name")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in instead" })).toHaveAttribute(
      "href",
      "/login"
    );
  });

  it("renders ForgotPasswordPage with reset form open", () => {
    wrap(<ForgotPasswordPage onAuthenticated={vi.fn()} />);
    expect(screen.getByText("Reset Your Password")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to Sign In/i })).toHaveAttribute(
      "href",
      "/login"
    );
  });
});
