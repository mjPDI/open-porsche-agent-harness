import { NavLink } from "react-router-dom";
import {
  PHeading,
  PDivider,
  PIcon,
} from "@porsche-design-system/components-react";
import "./Sidebar.css";

const navItems = [
  { to: "/", label: "Dashboard", icon: "home" as const },
  { to: "/threads", label: "Threads", icon: "chat" as const },
  { to: "/context", label: "Context", icon: "list" as const },
  { to: "/skills", label: "Skills", icon: "configurate" as const },
  { to: "/mcp", label: "MCP Inspector", icon: "wrench" as const },
];

export default function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <PHeading tag="h2" size="small">
          Agent Harness
        </PHeading>
      </div>
      <PDivider />
      <nav className="sidebar-nav">
        {navItems.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              `sidebar-link${isActive ? " sidebar-link--active" : ""}`
            }
          >
            <PIcon name={item.icon} size="small" aria-hidden="true" />
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>
    </aside>
  );
}
