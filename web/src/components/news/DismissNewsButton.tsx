import { X } from "lucide-react";

interface DismissNewsButtonProps {
  title: string;
  onClick: () => void;
}

export default function DismissNewsButton({ title, onClick }: DismissNewsButtonProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Dismiss "${title}"`}
      title="Dismiss"
      className="flex-shrink-0 self-start p-2 -m-1 rounded-md text-gray-500 dark:text-gray-400 hover:bg-black/5 dark:hover:bg-white/10 hover:text-gray-800 dark:hover:text-gray-100"
    >
      <X className="h-4 w-4" aria-hidden="true" />
    </button>
  );
}
