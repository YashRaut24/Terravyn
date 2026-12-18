import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeUser } from "../test/fixtures";
import { AuthForm } from "./AuthForm";

describe("AuthForm", () => {
  it("validates email and password before submitting login", async () => {
    const user = userEvent.setup();
    const loginSpy = vi.spyOn(api, "loginUser");
    render(<AuthForm onAuthenticated={vi.fn()} />);

    await user.type(screen.getByLabelText("Email"), "not-an-email");
    await user.click(screen.getByRole("button", { name: "Sign In" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please enter a valid email address."
    );

    await user.clear(screen.getByLabelText("Email"));
    await user.type(screen.getByLabelText("Email"), "alex@terravyn.test");
    await user.click(screen.getByRole("button", { name: "Sign In" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please enter your password."
    );
    expect(loginSpy).not.toHaveBeenCalled();
  });

  it("submits login and invokes onAuthenticated on success", async () => {
    const user = userEvent.setup();
    const authPayload = { token: "tok-1", user: makeUser() };
    const loginSpy = vi
      .spyOn(api, "loginUser")
      .mockResolvedValueOnce(authPayload);
    const onAuthenticated = vi.fn();

    render(<AuthForm onAuthenticated={onAuthenticated} notice="Session expired." />);
    expect(screen.getByRole("status")).toHaveTextContent("Session expired.");

    await user.type(screen.getByLabelText("Email"), "  alex@terravyn.test  ");
    await user.type(screen.getByLabelText("Password"), "password123");
    await user.click(screen.getByRole("button", { name: "Sign In" }));

    expect(loginSpy).toHaveBeenCalledWith({
      email: "alex@terravyn.test",
      password: "password123",
    });
    expect(onAuthenticated).toHaveBeenCalledWith(authPayload);
  });

  it("switches to register mode, validates name/password length, and registers", async () => {
    const user = userEvent.setup();
    const authPayload = { token: "tok-2", user: makeUser() };
    const registerSpy = vi
      .spyOn(api, "registerUser")
      .mockResolvedValueOnce(authPayload);
    const onAuthenticated = vi.fn();

    render(<AuthForm onAuthenticated={onAuthenticated} />);
    await user.click(screen.getByRole("tab", { name: "Create Account" }));

    await user.type(screen.getByLabelText("Full Name"), "A");
    await user.type(screen.getByLabelText("Email"), "alex@terravyn.test");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(screen.getByRole("button", { name: "Create Account" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please enter your full name (at least 2 characters)."
    );

    await user.type(screen.getByLabelText("Full Name"), "lex Rivera");
    await user.click(screen.getByRole("button", { name: "Create Account" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Password must be at least 8 characters long."
    );

    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), "strongpassword");
    await user.click(screen.getByRole("button", { name: "Create Account" }));

    expect(registerSpy).toHaveBeenCalledWith({
      name: "Alex Rivera",
      email: "alex@terravyn.test",
      password: "strongpassword",
    });
    expect(onAuthenticated).toHaveBeenCalledWith(authPayload);
  });
});
