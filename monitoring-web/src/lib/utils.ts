// Vendored from shadcndashboard/shadcndashboard@386235c3199168fa743db593d7acf014a40f1ca1.
import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
