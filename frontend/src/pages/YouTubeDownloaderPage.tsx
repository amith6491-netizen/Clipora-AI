import { YouTubeDownloaderPanel } from "../components/video/YouTubeDownloaderPanel";

export function YouTubeDownloaderPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">YouTube Short Downloader</h1>
        <p className="mt-1 text-sm text-slate-400">
          Paste any YouTube Short or video link to download it directly in high-quality MP4 without editing or AI splitting.
        </p>
      </div>

      <YouTubeDownloaderPanel />
    </div>
  );
}
