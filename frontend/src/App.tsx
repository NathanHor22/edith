import { createRoot } from "react-dom/client";
import { Live } from "./dashboard/live";
import { Fleet } from "./fleet/Fleet";
import { Battery } from "./analytics/Battery";
import "./dashboard/live.css";

const route = location.pathname.split("/").pop();
const Page = route === "fleet" ? Fleet : route === "battery" ? Battery : Live;
createRoot(document.getElementById("root")!).render(<Page />);
