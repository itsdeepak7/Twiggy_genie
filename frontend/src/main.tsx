import { createRoot } from "react-dom/client";
import { App } from "./App";
import { GroupPage } from "./Group";
import "./style.css";

const group = location.pathname.match(/^\/g\/([\w-]+)/);
createRoot(document.getElementById("root")!).render(group ? <GroupPage code={group[1]} /> : <App />);
