import { redirect } from "next/navigation";

// The press page was removed (its content was placeholder). Redirect any visits
// (or stale links) to the home page. Safe to delete this folder entirely.
export default function PressPage() {
  redirect("/");
}
