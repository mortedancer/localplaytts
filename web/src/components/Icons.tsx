import type { SVGProps } from 'react';

type P = SVGProps<SVGSVGElement> & { size?: number };

export function Icon({ size = 16, children, ...rest }: P) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden {...rest}>
      {children}
    </svg>
  );
}

export const IFolder = (p: P) => <Icon {...p}><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></Icon>;
export const IMic = (p: P) => <Icon {...p}><rect x="9" y="2" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></Icon>;
export const IClock = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></Icon>;
export const ISettings = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1A2 2 0 1 1 7 4.2l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1A2 2 0 1 1 19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/></Icon>;
export const ISearch = (p: P) => <Icon {...p}><circle cx="11" cy="11" r="7"/><path d="m20 20-3-3"/></Icon>;
export const IPlus = (p: P) => <Icon {...p}><path d="M12 5v14M5 12h14"/></Icon>;
export const IMoon = (p: P) => <Icon {...p}><path d="M21 14.5A8.5 8.5 0 0 1 9.5 3 7 7 0 1 0 21 14.5Z"/></Icon>;
export const ISun = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></Icon>;
export const IPlay = (p: P) => <Icon {...p}><path d="M8 5v14l11-7Z" fill="currentColor" stroke="none"/></Icon>;
export const IPause = (p: P) => <Icon {...p}><rect x="6" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none"/><rect x="14" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none"/></Icon>;
export const IDownload = (p: P) => <Icon {...p}><path d="M12 3v12m0 0 4-4m-4 4-4-4M4 21h16"/></Icon>;
export const IUpload = (p: P) => <Icon {...p}><path d="M12 21V9m0 0 4 4m-4-4-4 4M4 3h16"/></Icon>;
export const ICheck = (p: P) => <Icon {...p}><path d="m5 12 5 5L20 7"/></Icon>;
export const IXmark = (p: P) => <Icon {...p}><path d="M6 6l12 12M18 6 6 18"/></Icon>;
export const IChevron = (p: P) => <Icon {...p}><path d="m9 6 6 6-6 6"/></Icon>;
export const IChevronDown = (p: P) => <Icon {...p}><path d="m6 9 6 6 6-6"/></Icon>;
export const IUser = (p: P) => <Icon {...p}><circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/></Icon>;
export const IUsers = (p: P) => <Icon {...p}><circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M3 20a6 6 0 0 1 12 0M14 20a5 5 0 0 1 7 0"/></Icon>;
export const IScene = (p: P) => <Icon {...p}><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18"/></Icon>;
export const ISpark = (p: P) => <Icon {...p}><path d="M12 2v6M12 16v6M4.9 4.9l4.2 4.2M14.9 14.9l4.2 4.2M2 12h6M16 12h6M4.9 19.1l4.2-4.2M14.9 9.1l4.2-4.2"/></Icon>;
export const IBolt = (p: P) => <Icon {...p}><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z" fill="currentColor" stroke="none"/></Icon>;
export const IHelp = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.2 2.4c-.8.3-1.2.8-1.2 1.6V14"/><circle cx="12" cy="17" r=".6" fill="currentColor" stroke="none"/></Icon>;
export const IBell = (p: P) => <Icon {...p}><path d="M6 9a6 6 0 1 1 12 0c0 7 2 7 2 9H4c0-2 2-2 2-9Z"/><path d="M10 21a2 2 0 0 0 4 0"/></Icon>;
export const IFilter = (p: P) => <Icon {...p}><path d="M4 5h16l-6 8v5l-4 2v-7Z"/></Icon>;
export const IGrid = (p: P) => <Icon {...p}><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></Icon>;
export const IList = (p: P) => <Icon {...p}><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></Icon>;
export const IGpu = (p: P) => <Icon {...p}><rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 17v3M12 17v3M17 17v3M7 7V4M12 7V4M17 7V4"/></Icon>;
export const ITemp = (p: P) => <Icon {...p}><path d="M10 14V6a2 2 0 1 1 4 0v8a3.5 3.5 0 1 1-4 0Z"/></Icon>;
export const IDot = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="4" fill="currentColor" stroke="none"/></Icon>;
export const IMore = (p: P) => <Icon {...p}><circle cx="6" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="18" cy="12" r="1.4" fill="currentColor" stroke="none"/></Icon>;
export const IRefresh = (p: P) => <Icon {...p}><path d="M21 12a9 9 0 1 1-2.3-6M21 3v6h-6"/></Icon>;
export const IKey = (p: P) => <Icon {...p}><circle cx="8" cy="12" r="4"/><path d="M12 12h9l-2 2 2 2"/></Icon>;
export const IWallet = (p: P) => <Icon {...p}><rect x="2" y="6" width="20" height="14" rx="2"/><path d="M2 10h20"/><circle cx="17" cy="15" r="1.2"/></Icon>;
export const IDoc = (p: P) => <Icon {...p}><path d="M7 3h8l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z"/><path d="M15 3v5h5"/></Icon>;
export const IWarn = (p: P) => <Icon {...p}><path d="M12 3 2 20h20L12 3Z"/><path d="M12 9v6M12 18h.01"/></Icon>;
export const IInfo = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 8h.01"/></Icon>;
export const IWave = (p: P) => <Icon {...p}><path d="M3 12c2-6 4-6 6 0s4 6 6 0 4-6 6 0"/></Icon>;
export const IMusic = (p: P) => <Icon {...p}><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></Icon>;
export const ICloud = (p: P) => <Icon {...p}><path d="M7 18h11a4 4 0 0 0 0-8 6 6 0 0 0-11-2A4.5 4.5 0 0 0 7 18Z"/></Icon>;
export const ICrown = (p: P) => <Icon {...p}><path d="m3 8 4 4 5-8 5 8 4-4v10H3V8Z"/></Icon>;
export const IHome = (p: P) => <Icon {...p}><path d="m4 11 8-8 8 8"/><path d="M6 10v10h12V10"/></Icon>;
export const IImport = (p: P) => <Icon {...p}><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M4 21h16"/></Icon>;
export const IBook = (p: P) => <Icon {...p}><path d="M4 19a2 2 0 0 1 2-2h14"/><path d="M6 17V5a2 2 0 0 1 2-2h12v16H8a2 2 0 0 1-2-2Z"/></Icon>;
export const IShield = (p: P) => <Icon {...p}><path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6l-7-3Z"/></Icon>;
export const ILogout = (p: P) => <Icon {...p}><path d="M10 17v2a2 2 0 0 0 2 2h7V3h-7a2 2 0 0 0-2 2v2"/><path d="M4 12h11m0 0-3-3m3 3-3 3"/></Icon>;
export const IDice = (p: P) => <Icon {...p}><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="1" fill="currentColor" stroke="none"/><circle cx="16" cy="8" r="1" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="8" cy="16" r="1" fill="currentColor" stroke="none"/><circle cx="16" cy="16" r="1" fill="currentColor" stroke="none"/></Icon>;
export const IHourglass = (p: P) => <Icon {...p}><path d="M6 3h12M6 21h12M7 3c0 5 10 5 10 9s-10 4-10 9"/></Icon>;
export const ITrash = (p: P) => <Icon {...p}><path d="M4 7h16M9 7V4h6v3M8 7l1 14h6l1-14"/></Icon>;
export const IPencil = (p: P) => <Icon {...p}><path d="M4 20h4L19 9l-4-4L4 16v4Z"/><path d="m15 5 4 4"/></Icon>;
export const ICopy = (p: P) => <Icon {...p}><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M4 16V6a2 2 0 0 1 2-2h10"/></Icon>;
export const ILink = (p: P) => <Icon {...p}><path d="M10 13a5 5 0 0 0 7 0l2-2a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-2 2a5 5 0 0 0 7 7l1-1"/></Icon>;
export const IMenu = (p: P) => <Icon {...p}><path d="M4 6h16M4 12h16M4 18h16"/></Icon>;
export const IArrowLeft = (p: P) => <Icon {...p}><path d="M19 12H5m0 0 6-6M5 12l6 6"/></Icon>;
export const IZoom = (p: P) => <Icon {...p}><circle cx="11" cy="11" r="7"/><path d="m21 21-3.5-3.5M11 8v6M8 11h6"/></Icon>;
export const IUndo = (p: P) => <Icon {...p}><path d="M3 8h11a5 5 0 1 1 0 10H8"/><path d="M7 4 3 8l4 4"/></Icon>;
export const IExport = (p: P) => <Icon {...p}><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M5 21h14"/></Icon>;
export const IFile = (p: P) => <Icon {...p}><path d="M6 3h8l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z"/></Icon>;
export const ITheater = (p: P) => <Icon {...p}><circle cx="9" cy="10" r="5"/><circle cx="15" cy="10" r="5"/><path d="M6 16c2 3 4 3 6 0 2 3 4 3 6 0"/></Icon>;
export const ISkull = (p: P) => <Icon {...p}><path d="M12 3a8 8 0 0 0-6 13v3h4v-2h4v2h4v-3a8 8 0 0 0-6-13Z"/><circle cx="9" cy="11" r="1.2" fill="currentColor" stroke="none"/><circle cx="15" cy="11" r="1.2" fill="currentColor" stroke="none"/></Icon>;
export const IBird = (p: P) => <Icon {...p}><path d="M8 12c0-5 4-8 8-8 0 3-1 6-4 7 4 0 7 2 8 6-4-1-8-1-12 1-1-2-1-4 0-6Z"/><circle cx="14.5" cy="6.5" r=".7" fill="currentColor" stroke="none"/></Icon>;
export const IMasks = (p: P) => <Icon {...p}><path d="M5 8c0-3 3-5 7-5s7 2 7 5c0 5-3 9-7 9S5 13 5 8Z"/><path d="M9 10v.5M15 10v.5M9 14c1 .8 2 .8 3 0"/></Icon>;
export const IChip = (p: P) => <Icon {...p}><rect x="7" y="7" width="10" height="10" rx="1"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5M4 6l3 3M17 17l3 3M4 18l3-3M17 7l3-3"/></Icon>;
export const IEye = (p: P) => <Icon {...p}><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></Icon>;
export const IStar = (p: P) => <Icon {...p}><path d="m12 3 2.4 5.5L20 9.2l-4.4 3.8L16.8 21 12 17.8 7.2 21l1.2-8L4 9.2l5.6-.7Z"/></Icon>;
export const IWhisper = (p: P) => <Icon {...p}><path d="M4 8v8h4l5 4V4L8 8H4Z"/><path d="M16 9v6"/></Icon>;
export const INote = (p: P) => <Icon {...p}><path d="M5 4h11l3 3v13H5V4Z"/><path d="M8 10h8M8 14h6"/></Icon>;
export const IStop = (p: P) => <Icon {...p}><rect x="6" y="6" width="12" height="12" rx="1" fill="currentColor" stroke="none"/></Icon>;
export const ISpeaker = (p: P) => <Icon {...p}><path d="M3 10v4h3l4 3V7L6 10H3Z"/><path d="M16 9a3.5 3.5 0 0 1 0 6"/></Icon>;
export const ICheckCircle = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></Icon>;
export const IError = (p: P) => <Icon {...p}><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></Icon>;
export const IGrip = (p: P) => <Icon {...p}><circle cx="8" cy="7" r="1" fill="currentColor" stroke="none"/><circle cx="8" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="8" cy="17" r="1" fill="currentColor" stroke="none"/><circle cx="16" cy="7" r="1" fill="currentColor" stroke="none"/><circle cx="16" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="16" cy="17" r="1" fill="currentColor" stroke="none"/></Icon>;
export const ILock = (p: P) => <Icon {...p}><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></Icon>;
export const IHistory = (p: P) => <Icon {...p}><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M12 7v5l3 2"/></Icon>;
export const IModels = (p: P) => <Icon {...p}><rect x="3" y="4" width="7" height="7" rx="1"/><rect x="14" y="4" width="7" height="7" rx="1"/><rect x="8" y="14" width="8" height="7" rx="1"/></Icon>;
export const IJournal = (p: P) => <Icon {...p}><path d="M5 3h11a2 2 0 0 1 2 2v16H7a2 2 0 0 1-2-2V3Z"/><path d="M9 8h6M9 12h6"/></Icon>;
export const IPerson = (p: P) => <Icon {...p}><circle cx="12" cy="8" r="3.2"/><path d="M5.5 20a6.5 6.5 0 0 1 13 0"/></Icon>;
export const ILines = (p: P) => <Icon {...p}><path d="M5 6h14M5 12h10M5 18h12"/></Icon>;
export const IShieldOk = (p: P) => <Icon {...p}><path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6l-7-3Z"/><path d="m8.5 12 2.5 2.5 4.5-5"/></Icon>;
export const ILight = (p: P) => <Icon {...p}><path d="M9 18h6M10 21h4"/><path d="M8 14a5 5 0 1 1 8 0c-.8 1.2-2 2-2 4H10c0-2-1.2-2.8-2-4Z"/></Icon>;
export const ISave = (p: P) => <Icon {...p}><path d="M5 3h11l4 4v14H5V3Z"/><path d="M8 3v6h8V3M8 21v-7h8v7"/></Icon>;

export function LogoMark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#614DE0" />
      <path d="M12 8.5v15l12-7.5-12-7.5z" fill="#fff" />
    </svg>
  );
}

export function LogoMasks({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#614DE0" />
      <path d="M8.5 12c0-2.4 2-4.2 4.5-4.2S17.5 9.6 17.5 12c0 3.2-1.8 5.7-4.5 5.7S8.5 15.2 8.5 12Z" fill="#F3E8FF"/>
      <path d="M14.5 12c0-2.4 2-4.2 4.5-4.2S23.5 9.6 23.5 12c0 3.2-1.8 5.7-4.5 5.7S14.5 15.2 14.5 12Z" fill="#2A2040"/>
      <circle cx="11.4" cy="11.6" r="0.7" fill="#2A2040"/>
      <circle cx="20.6" cy="11.6" r="0.7" fill="#F3E8FF"/>
    </svg>
  );
}
