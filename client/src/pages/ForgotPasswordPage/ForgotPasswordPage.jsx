import { AuthForm } from "../../components/AuthForm/AuthForm";
import { Link, useRouter } from "../../router/Router";
import "./ForgotPasswordPage.css";

export function ForgotPasswordPage({ onAuthenticated }) {
  const { navigate } = useRouter();

  return (
    <div className="forgot-password-page">
      <AuthForm
        initialMode="login"
        initialResetOpen
        hideTabs
        showIntro={false}
        onAuthenticated={onAuthenticated}
        onOpenLegal={(doc) => navigate(doc === "privacy" ? "/privacy" : "/terms")}
      />
      <div className="forgot-password-footer">
        <Link to="/login" className="forgot-password-link">
          ← Back to Sign In
        </Link>
        <span>·</span>
        <Link to="/signup" className="forgot-password-link">
          Create Account
        </Link>
      </div>
    </div>
  );
}

export default ForgotPasswordPage;
