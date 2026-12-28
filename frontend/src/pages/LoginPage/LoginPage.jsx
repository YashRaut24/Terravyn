import { AuthForm } from "../../components/AuthForm/AuthForm";
import { useAuth } from "../../context/AuthContext";
import { Link, useRouter } from "../../router/Router";
import "./LoginPage.css";

export function LoginPage({ onAuthenticated }) {
  const { sessionNotice } = useAuth();
  const { navigate } = useRouter();

  return (
    <div className="login-page">
      <AuthForm
        initialMode="login"
        hideTabs
        showIntro
        notice={sessionNotice}
        onAuthenticated={onAuthenticated}
        onOpenLegal={(doc) => navigate(doc === "privacy" ? "/privacy" : "/terms")}
      />
      <div className="login-page-footer">
        <span>Don&apos;t have an account?</span>
        <Link to="/signup" className="login-page-link">
          Create an account
        </Link>
        <span>·</span>
        <Link to="/forgot-password" className="login-page-link">
          Forgot password?
        </Link>
      </div>
    </div>
  );
}

export default LoginPage;
