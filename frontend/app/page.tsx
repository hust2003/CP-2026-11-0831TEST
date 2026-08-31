import { redirect } from "next/navigation";

/**
 * Root route → the Prepare tab (map-first platform, spec §4.2).
 * The old module hub survives at /dev-hub for development access.
 */
export default function HomePage() {
  redirect("/prepare");
}
