import Link from "next/link";
import { AddProject } from "./components/add-project";
import { ProjectList } from "./components/project-list";
import { Button } from "@transly/ui";

export default function HomePage() {
  return (
    <main className="min-h-screen p-8">
      <div className="mx-auto max-w-5xl">
        <header className="mb-8 flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold">Transly</h1>
            <p className="text-gray-600">
              Greek-English book and document translation
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Link href="/dashboard">
              <Button variant="secondary">Dashboard</Button>
            </Link>
            <Link href="/projects/new">
              <Button>New Project</Button>
            </Link>
          </div>
        </header>

        <section>
          <h2 className="mb-4 text-xl font-semibold">Projects</h2>
          <ProjectList />
          <AddProject />
        </section>
      </div>
    </main>
  );
}
