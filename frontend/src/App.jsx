import { useState } from "react";
import AdminDashboard from "./components/AdminDashboard.jsx";
import ProcurementRequestForm from "./components/ProcurementRequestForm.jsx";

export default function App() {
  const [activeView, setActiveView] = useState("request");

  return (
    <>
      <nav className="app-nav" aria-label="Primary">
        <button
          className={activeView === "request" ? "app-nav__tab app-nav__tab--active" : "app-nav__tab"}
          type="button"
          onClick={() => setActiveView("request")}
        >
          New Request
        </button>
        <button
          className={activeView === "dashboard" ? "app-nav__tab app-nav__tab--active" : "app-nav__tab"}
          type="button"
          onClick={() => setActiveView("dashboard")}
        >
          Admin Dashboard
        </button>
      </nav>
      {activeView === "dashboard" ? <AdminDashboard /> : <ProcurementRequestForm />}
    </>
  );
}
