import { AuthForm } from "../../components/AuthForm/AuthForm";
import { Link, useRouter } from "../../router/Router";
import "./SignupPage.css";

export function SignupPage({ onAuthenticated }) {
  const { navigate } = useRouter();

  return (
    <div className="signup-page">
      <AuthForm
        initialMode="register"
        hideTabs
        showIntro
        onAuthenticated={onAuthenticated}
        onOpenLegal={(doc) => navigate(doc === "privacy" ? "/privacy" : "/terms")}
      />
      <div className="signup-page-footer">
        <span>Already have an account?</span>
        <Link to="/login" className="signup-page-link">
          Sign in instead
        </Link>
      </div>
    </div>
  );
}

export default SignupPage;
