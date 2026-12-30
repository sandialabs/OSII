import { useOutletContext } from "react-router-dom";
import { WorkbenchHome } from "../components/WorkbenchHome";

export function HomePage() {
  const replayWelcomeTour = useOutletContext<(() => void) | null>();
  return <WorkbenchHome setupPath="/intake" offlineIntakePath={replayWelcomeTour ? "/intake/advanced" : undefined} />;
}
