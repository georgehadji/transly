import { useState } from "react";
import "./App.css";

const WEB_APP_URL = "http://localhost:3000";

function App() {
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);

  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center justify-between border-b bg-white px-4 py-2">
        <div className="flex items-center gap-2">
          <h1 className="text-lg font-bold">Transly Desktop</h1>
          <span className="rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800">
            Beta
          </span>
        </div>
        <div className="text-sm text-gray-500">
          {isLoading ? "Loading web app..." : "Connected"}
        </div>
      </header>

      <main className="flex-1 overflow-hidden">
        {hasError ? (
          <div className="flex h-full flex-col items-center justify-center p-8 text-center">
            <h2 className="text-xl font-semibold text-red-600">
              Could not load Transly web app
            </h2>
            <p className="mt-2 text-gray-600">
              Make sure the web app is running at{" "}
              <code className="rounded bg-gray-100 px-1">{WEB_APP_URL}</code>
            </p>
          </div>
        ) : (
          <iframe
            src={WEB_APP_URL}
            className="h-full w-full border-0"
            title="Transly Web App"
            onLoad={() => setIsLoading(false)}
            onError={() => setHasError(true)}
            allow="clipboard-read; clipboard-write"
          />
        )}
      </main>
    </div>
  );
}

export default App;
