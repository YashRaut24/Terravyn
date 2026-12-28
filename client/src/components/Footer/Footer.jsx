import { Link } from "../../router/Router";
import "./Footer.css";

export function Footer() {
  return (
    <footer className="app-footer">
      <span className="muted-text">© {new Date().getFullYear()} Terravyn</span>
      <div className="footer-links">
        <Link to="/how-it-works" className="footer-link">
          How It Works
        </Link>
        <Link to="/terms" className="footer-link">
          Terms of Service
        </Link>
        <Link to="/privacy" className="footer-link">
          Privacy Policy
        </Link>
      </div>
    </footer>
  );
}
