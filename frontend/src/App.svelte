<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { fade } from 'svelte/transition';
  import type { TransitionConfig } from 'svelte/transition';
  import { cubicOut } from 'svelte/easing';
  import type { MediaItem, EditableSystem } from './types';
  import { collectionPrice, fetchCollection, fetchCollectionIndex, fetchVisibleCollectionPage, isCollectionItem, isCollectionOverview, mediaWithArtworkUrls, omitUnchangedArtwork, type CollectionIndexItem, type CollectionOverview, type GameArtField } from './collection';
  import { matchesLibrarySearch } from './librarySearch';
  import { createLocalWishlistStore, sameWishlistValue } from './localWishlist';
  import MusicReleasePicker, { type MusicReleaseData } from './MusicReleasePicker.svelte';
  import CollectionValuePanel from './CollectionValuePanel.svelte';
  import PriceEditionFields from './PriceEditionFields.svelte';
  import PriceHistoryPanel from './PriceHistoryPanel.svelte';
  import {
    barcodeDigits, discogsPageUrl, editionLabel, editionsFor, editionValue, effectiveEdition, hasNoPrices, isStalePrice,
    manualValue, parsePriceData, priceFetches, priceSearchUrl, targetPrice, targetReached, withManualPrices,
    type Edition, type PriceSettings,
  } from './priceEditions';
  import type { LocalWishlistConflict, LocalWishlistDocument, LocalWishlistEntry, SyncedWishlistConflict } from './localWishlist';

  type Stage = 'boot' | 'console' | 'library' | 'details';
  type Category = 'Games' | 'Music';
  type GameRating = 'RP' | 'E' | 'E10+' | 'T' | 'M' | 'AO';
  type LibraryView = 'owned' | 'wishlist';
  type AdminLibraryTab = 'games' | 'music' | 'wishlists';

  type WishlistKind = 'console' | 'games' | 'music';

  type WishlistMediaItem = MediaItem & {
    wishlistId: string;
    wishlistKind: 'games' | 'music';
  };

  type WishlistGameChange = {
    wishlistId: string;
    base: WishlistMediaItem | null;
    item: WishlistMediaItem | null;
  };
  type QueuedWishlistGameChange = { key: string; change: WishlistGameChange };
  type WishlistGameConflict = QueuedWishlistGameChange & { current: WishlistMediaItem | null };

  type WishlistSystemItem = EditableSystem & {
    wishlistId: string;
    wishlistKind: 'console';
  };

  type WishlistAdminSection = 'console' | 'games' | 'music';
  type BulkUploadSection = 'console' | 'games' | 'music';

  type HistoryState = {
    stage: Stage;
    category: Category | null;
    console: string | null;
    itemId: number | null;
    page: number;
  };

  type AdminForm = {
    id: number | null;
    title: string;
    category: Category;
    platform: string;
    publishers: string[];
    gameGenres: string[];
    release_date: string;
    year_released: string;
    rating: GameRating;
    players: string;
    cooperative: string;
    artist: string;
    musicGenre: string;
    tags: string;
    cover_image: string | null;
    spine_image: string | null;
    disc_image: string | null;
    notes: string;
    starRating: number | null;
    ownedEdition: string;
    manualPrices: Partial<Record<Edition, string>>;
    forgetListing: boolean;
    priceSettings?: { barcode?: string; target?: string };
  };

  type WishlistSystemForm = {
    id: string | null;
    name: string;
    shortName: string;
    logo: string;
    logoImage: string | null;
    caseType: '' | 'disc' | 'cartridge' | 'hybrid';
    appearancePreset: string;
  };

  type ArtPickerSource = 'launchbox' | 'music';
  type LaunchboxArtKind = 'cover' | 'disc' | 'spine';
  type DataSource = 'launchbox' | 'mobygames' | 'rawg' | 'igdb' | 'libretro' | 'wikidata' | 'cache' | 'unknown';
  type DetailTagTone = 'blue' | 'cyan' | 'green' | 'amber' | 'rose' | 'violet';

  type DetailTag = {
    label: string;
    query: string;
    tone: DetailTagTone;
  };

  type BulkResultEntry = {
    line: string;
    status: 'success' | 'error' | 'needs_review';
    message: string;
    id?: number;
    platform?: string;
    candidates?: Array<Record<string, any>>;
    resolving?: boolean;
    resolved?: boolean;
    unconfirmed?: boolean;
    uploadKind?: 'games' | 'music';
  };

  type DetailPriceEntry = {
    edition: Edition;
    label: string;
    value: number | null;
    url: string | null;
    manual: boolean;
    owned: boolean;
    premium: number | null;
  };

  type DetailPriceData = {
    entries: DetailPriceEntry[];
    owned: DetailPriceEntry | null;
    source: 'pricecharting' | 'discogs' | 'ebay' | 'manual' | '';
    estimate: boolean;
    basis: 'asking' | 'sold';
  };

  type ConsoleOption = {
    name: string;
    shortName: string;
    logo: string;
    logoImage?: string;
    caseType?: 'disc' | 'cartridge' | 'hybrid';
    appearancePreset?: string | null;
  };

  type PricingStatus = {
    ebay: { configured: boolean; calls_today: number; daily_limit: number; blocked_seconds: number };
    discogs: { configured: boolean; blocked_seconds: number };
    pricecharting: { blocked_seconds: number };
  };

  type FetchToolKey = 'gameArt' | 'gameDetails' | 'gamePrice' | 'musicArt' | 'musicDetails' | 'musicPrice';

  type FetchToolActivityEntry = {
    key: string;
    line: string;
    status: 'running' | 'success' | 'error';
    message: string;
  };

  type PriceJob = {
    item_id: number;
    status: 'queued' | 'running' | 'failed' | 'superseded';
    message: string | null;
  };
  type PriceWorkerState = 'disabled' | 'running' | 'stopped';

  function isPriceJob(value: unknown): value is PriceJob {
    if (!value || typeof value !== 'object') return false;
    if (!('item_id' in value) || typeof value.item_id !== 'number'
      || !Number.isSafeInteger(value.item_id) || value.item_id < 1) return false;
    if (!('status' in value) || (value.status !== 'queued' && value.status !== 'running'
      && value.status !== 'failed' && value.status !== 'superseded')) return false;
    return 'message' in value && (value.message === null || typeof value.message === 'string');
  }

  type FetchToolState = {
    running: boolean;
    runningAction: 'empty' | 'all' | 'stale' | null;
    processed: number;
    total: number;
    progress: number;
    showProgress: boolean;
    statusText: string;
    errorText: string;
    updatedCount: number;
    activity: FetchToolActivityEntry[];
  };

  const ZOOM_TRANSITION_MS = 520;
  const configuredApiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '').trim();
  const isLocalPreviewHost = typeof window !== 'undefined'
    && /^(localhost|127\.0\.0\.1)$/i.test(window.location.hostname);
  const API_BASE_URL = configuredApiBaseUrl
    || (isLocalPreviewHost ? '' : 'https://ps2-media-library-api.fly.dev');

  const fallbackConsoles: ConsoleOption[] = [
    { name: 'PlayStation 2', shortName: 'PS2', logo: 'PS2',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg' },
    { name: 'PlayStation 3', shortName: 'PS3', logo: 'PS3',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg' },
    { name: 'PlayStation 4', shortName: 'PS4', logo: 'PS4',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg' },
    { name: 'Nintendo DS', shortName: 'NDS', logo: 'NDS',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg' },
    { name: 'Nintendo 3DS', shortName: '3DS', logo: '3DS',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg' },
    { name: 'Wii', shortName: 'Wii', logo: 'Wii',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/b/bc/Wii.svg' },
    { name: 'Xbox', shortName: 'XBX', logo: 'XBX',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/0/06/Xbox_wordmark.svg' },
    { name: 'Xbox 360', shortName: '360', logo: '360',
      logoImage: 'https://upload.wikimedia.org/wikipedia/commons/1/1b/Xbox_360_logo.svg' },
  ];

  const gameRatingOptions: GameRating[] = ['RP', 'E', 'E10+', 'T', 'M', 'AO'];
  const gameGenreDefaults = [
    'Action',
    'Action-Adventure',
    'Adventure',
    'Fighting',
    'Horror',
    'Platformer',
    'Puzzle',
    'Racing',
    'RPG',
    'Shooter',
    'Simulation',
    'Sports',
    'Strategy',
  ];
  const musicGenreDefaults = [
    'Alternative', 'Alternative Rock', 'Ambient', 'Blues', 'Classical', 'Country',
    'Dance', 'Disco', 'Drum & Bass', 'Electronic', 'Experimental', 'Folk',
    'Funk', 'Grunge', 'Hard Rock', 'Hip-Hop', 'House', 'Indie', 'Indie Rock',
    'Jazz', 'Metal', 'New Wave', 'Pop', 'Post-Punk', 'Progressive Rock', 'Punk',
    'R&B', 'Reggae', 'Rock', 'Soul', 'Soundtrack', 'Synth-pop', 'Techno',
    'Trip Hop', 'World',
  ];
  const publisherDefaults = [
    'Activision',
    'Atari',
    'Bandai Namco Entertainment',
    'Bethesda Softworks',
    'Capcom',
    'Electronic Arts',
    'Konami',
    'Microsoft Game Studios',
    'Nintendo',
    'Rockstar Games',
    'Sega',
    'Sony Computer Entertainment',
    'Square Enix',
    'THQ',
    'Take-Two Interactive',
    'Ubisoft',
    'Warner Bros. Games',
  ];
  const cooperativeOptions = ['No', 'Yes'];
  const SITE_LOGO_SRC = '/brand-logo.png';
  const BOOT_VIDEO_SRC = (import.meta.env.VITE_BOOT_INTRO_SRC || '').trim() || 'https://media.theavenoircollection.com/ps2-intro.mov';
  const BOOT_MOBILE_VIDEO_SRC = (import.meta.env.VITE_BOOT_MOBILE_SRC || '').trim() || 'https://media.theavenoircollection.com/ps2-intro.mov';

  function isMobileClient() {
    if (typeof navigator === 'undefined') return false;
    const ua = navigator.userAgent || '';
    if (/Android|iPhone|iPad|iPod|IEMobile|Opera Mini/i.test(ua)) return true;
    return navigator.maxTouchPoints > 1 && /Macintosh/i.test(ua);
  }

  const isMobile = isMobileClient();

  function shouldPreferMobileBootSource() {
    if (!BOOT_MOBILE_VIDEO_SRC) return false;
    if (isMobileClient()) return true;
    if (typeof navigator !== 'undefined') {
      const connection = (navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
      if (connection?.saveData) return true;
      if (connection?.effectiveType && /(^2g$|^slow-2g$)/i.test(connection.effectiveType)) return true;
    }
    return false;
  }

  function buildBootVideoSources() {
    const ordered = shouldPreferMobileBootSource()
      ? [BOOT_MOBILE_VIDEO_SRC, BOOT_VIDEO_SRC]
      : [BOOT_VIDEO_SRC, BOOT_MOBILE_VIDEO_SRC];
    return Array.from(new Set(ordered.map((value) => value?.trim()).filter(Boolean))) as string[];
  }

  const BOOT_VIDEO_SOURCES = buildBootVideoSources();
  const BOOT_VIDEO_PRELOAD = shouldPreferMobileBootSource() ? 'metadata' : 'auto';
  const CONSOLE_WISHLIST_KEY = 'ps2-console-wishlist';
  const GAME_WISHLIST_KEY = 'ps2-game-wishlist';
  const GAME_WISHLIST_CHANGE_PREFIX = 'ps2-game-wishlist-change-';
  const MUSIC_WISHLIST_KEY = 'ps2-music-wishlist';
  const WISHLIST_KINDS: WishlistKind[] = ['console', 'games', 'music'];
  const LOCAL_WISHLIST_KINDS: Array<'console' | 'music'> = ['console', 'music'];
  const consoleWishlistStore = createLocalWishlistStore<WishlistSystemItem>(
    CONSOLE_WISHLIST_KEY, (value) => validateWishlistItems<WishlistSystemItem>(value, 'console'),
  );
  const musicWishlistStore = createLocalWishlistStore<WishlistMediaItem>(
    MUSIC_WISHLIST_KEY, (value) => validateWishlistItems<WishlistMediaItem>(value, 'music'),
  );
  const DARK_MODE_KEY = 'ps2-dark-mode-enabled';
  const BOOT_VISITED_KEY = 'ps2-boot-visited';
  const BOOT_SKIP_TIME = 6;
  const LOCAL_STAR_RATING_OVERRIDES_KEY = 'ps2-local-star-rating-overrides';
  const fetchToolEntries: Array<{ key: FetchToolKey; title: string; description: string }> = [
    { key: 'gameArt', title: 'Game Art', description: 'Fetch cover, spine, and disc art for games in libraries and wish lists.' },
    { key: 'gameDetails', title: 'Game Details', description: 'Fetch notes, genre, publisher, release, ESRB, players, and co-op data.' },
    { key: 'gamePrice', title: 'Game Price', description: 'Fetch eBay prices (PriceCharting without eBay keys) for up to 15 games per run, stopping if the provider refuses.' },
    { key: 'musicArt', title: 'Album Art', description: 'Fetch album covers for music entries in libraries and wish lists.' },
    { key: 'musicDetails', title: 'Album Details', description: 'Fetch music genre and release details for libraries and wish lists.' },
    { key: 'musicPrice', title: 'Album Price', description: 'Fetch Discogs and eBay price data for music entries in libraries and wish lists.' },
  ];

  function apiPath(path: string) {
    if (!API_BASE_URL) return path;
    return `${API_BASE_URL.replace(/\/$/, '')}${path}`;
  }

  type SharedItemLink = { kind: 'none' } | { kind: 'invalid' } | { kind: 'item'; token: string };

  function readSharedItemLink(): SharedItemLink {
    const values = new URL(window.location.href).searchParams.getAll('item');
    if (!values.length) return { kind: 'none' };
    if (values.length !== 1 || !/^[a-f0-9]{32}$/.test(values[0])) return { kind: 'invalid' };
    return { kind: 'item', token: values[0] };
  }

  const initialSharedItem = readSharedItemLink();
  let sharedItemLoading = initialSharedItem.kind === 'item';
  let sharedItemError = initialSharedItem.kind === 'invalid' ? 'This item link is invalid.' : '';
  let sharedItemRetryToken: string | null = initialSharedItem.kind === 'item' ? initialSharedItem.token : null;
  let sharedItemRequestId = 0;
  let sharedItemAbort: AbortController | null = null;
  let shareLinkMessage = '';

  let stage: Stage = 'boot';
  let category: Category | null = null;
  let selectedConsole: string | null = null;
  let libraryView: LibraryView = 'owned';
  let media: MediaItem[] = [];
  let collectionIndex: CollectionIndexItem[] = [];
  let collectionIndexReady = false;
  let visiblePageKey = '';
  let visiblePageAbort: AbortController | null = null;
  let visiblePageRequestId = 0;
  let visiblePageLoading = false;
  let allMedia: MediaItem[] = [];
  let selectedItem: MediaItem | null = null;
  let selectedWishlistItem: WishlistMediaItem | null = null;
  let selectedWishlistConsole: WishlistSystemItem | null = null;
  let consoleWishlist: WishlistSystemItem[] = [];
  let gameWishlist: WishlistMediaItem[] = [];
  let persistedGameWishlist: WishlistMediaItem[] = [];
  let gameWishlistChangeSequence = 0;
  let gameWishlistGeneration = 0;
  let gameWishlistSyncing = false;
  let gameWishlistSyncRequested = false;
  let gameWishlistStorageError = '';
  let gameWishlistUnsavedBases = new Map<string, WishlistMediaItem>();
  let gameWishlistLoadError = '';
  let gameWishlistSyncError = '';
  let gameWishlistConflicts: WishlistGameConflict[] = [];
  let musicWishlist: WishlistMediaItem[] = [];
  let unreadableWishlistStorage: Partial<Record<WishlistKind, string>> = {};
  let localWishlistStorageErrors: Partial<Record<'console' | 'music', string>> = {};
  let localWishlistSyncErrors: Partial<Record<'console' | 'music', string>> = {};
  const localWishlistSyncing: Record<'console' | 'music', boolean> = { console: false, music: false };
  const localWishlistSyncRequested: Record<'console' | 'music', boolean> = { console: false, music: false };
  let localWishlistReady: Record<'console' | 'music', boolean> = { console: false, music: false };
  let localWishlistRevisions: Record<'console' | 'music', number> = { console: -1, music: -1 };
  let consoleWishlistConflicts: LocalWishlistConflict<WishlistSystemItem>[] = [];
  let musicWishlistConflicts: LocalWishlistConflict<WishlistMediaItem>[] = [];
  let consoleServerConflicts: SyncedWishlistConflict<WishlistSystemItem>[] = [];
  let musicServerConflicts: SyncedWishlistConflict<WishlistMediaItem>[] = [];
  let wishlistConsoleEditBase: WishlistSystemItem | null = null;
  $: localWishlistConflicts = [
    ...consoleWishlistConflicts.map((conflict) => ({ kind: 'console' as const, conflict })),
    ...musicWishlistConflicts.map((conflict) => ({ kind: 'music' as const, conflict })),
  ];
  $: serverWishlistConflicts = [
    ...consoleServerConflicts.map((conflict) => ({ kind: 'console' as const, conflict })),
    ...musicServerConflicts.map((conflict) => ({ kind: 'music' as const, conflict })),
  ];
  let darkModeEnabled = false;

  let bootVideoRef: HTMLVideoElement | null = null;
  let bootMuted = true;  // true = muted until first user interaction
  let bootTextVisible = false;
  let bootError = false;
  const returningVisitor = localStorage.getItem(BOOT_VISITED_KEY) === 'true';
  let bootHover: Category = 'Games';
  let bootSoundIndicator = '';
  let bootSoundIndicatorVisible = false;
  let bootSoundIndicatorTimeout: ReturnType<typeof setTimeout> | null = null;
  let bootStartAt = returningVisitor ? BOOT_SKIP_TIME : 0;
  let bootStarted = false;
  let bootResumeAtSix = returningVisitor;
  let bootRescueTimeout: ReturnType<typeof setTimeout> | null = null;
  let bootPlaybackRetryInterval: ReturnType<typeof setInterval> | null = null;
  let bootLastTouchAt = 0;
  let bootSkipTapTimeout: ReturnType<typeof setTimeout> | null = null;

  const bootSkipHintText = isMobile ? 'Tap to skip intro' : 'Press spacebar to skip intro';
  $: bootMuteHintText = bootMuted
    ? (isMobile ? 'Double tap to enable audio' : 'Press M to enable audio')
    : (isMobile ? 'Double tap to mute' : 'Press M to mute');
  let bootHardFailTimeout: ReturnType<typeof setTimeout> | null = null;
  let bootSourceIndex = 0;
  let bootVideoSource = BOOT_VIDEO_SOURCES[0] ?? BOOT_VIDEO_SRC;
  let bootRevealAt = 9;
  const BOOT_RESCUE_TIMEOUT_MS = 5000;
  const BOOT_HARD_FAIL_OPEN_MS = 12000;
  const BOOT_LOOP_CEILING_TIME = 600;

  let transitionOverlay = false;
  let transitionOpacity = 0;
  let isTransitioning = false;
  let transitionSourceStage: Stage | null = null;
  let navigationTransitionId = 0;
  let transitionToBlack = false;
  let bootAudioFadeInMs = 0;
  let launchConsoleName: string | null = null;
  let launchItemId: number | null = null;

  let hoveredConsole: string | null = null;
  let hoveredItemId: number | null = null;
  let brokenCoverIds = new Set<number>();
  let brokenSpineIds = new Set<number>();
  let brokenDiscIds = new Set<number>();
  let consoleHeaderIdleVisible = true;
  let consoleHeaderHoverVisible = false;
  let consoleHeaderSwapTimeout: ReturnType<typeof setTimeout> | null = null;
  const CONSOLE_HEADER_FADE_MS = 500;

  let page = 0;
  let itemsPerPage = 15;
  let viewportWidth = 0;
  let collectionOverview: CollectionOverview | null = null;
  let overviewLoadState: 'loading' | 'ready' | 'error' = 'loading';
  let overviewLoadRequestId = 0;
  let overviewLoadAbort: AbortController | null = null;
  let allMediaLoadRequestId = 0;
  let allMediaLoadAbort: AbortController | null = null;
  let allMediaLoadState: 'loading' | 'ready' | 'error' = 'loading';
  let mediaLoadRequestId = 0;
  let mediaLoadAbort: AbortController | null = null;
  let libraryLoading = false;
  let libraryLoadError = '';

  let adminToken = '';
  let adminOpen = false;
    let adminMode: 'hub' | 'systems' | 'library' = 'hub';
    let libraryAdminTab: AdminLibraryTab = 'games';
    let adminContextItem: MediaItem | null = null;
  let wishlistAdminSection: WishlistAdminSection = 'console';
  let wishlistSystemForm: WishlistSystemForm = {
    id: null,
    name: '',
    shortName: '',
    logo: '',
    logoImage: null,
    caseType: '',
    appearancePreset: '',
  };
  let wishlistEditingId: string | null = null;
  let wishlistCreating = false;
  let adminPublisherChoice = '';
  let adminGameGenreChoice = '';
  let adminMusicGenreChoice = '';
  let adminCustomMusicGenre = '';
  let detailsEditMode = false;
  let adminEditingId: number | null = null;
  let adminPassword = '';
  let adminBusy = false;
  let priceJobs: PriceJob[] = [];
  let priceJobsLoaded = false;
  let priceJobsBusy = false;
  let priceJobsError = '';
  let priceWorkerState: PriceWorkerState | null = null;
  let priceJobsRequestId = 0;
  $: priceJobsNeedingAttention = priceJobs.filter((job) => job.status === 'failed' || job.status === 'superseded').length;
  let adminError = '';
  let adminMessage = '';
  let wishlistTransferError: { kind: WishlistKind; wishlistId: string; message: string } | null = null;
  let completedWishlistTransfers = new Set<string>();
  let launchboxFetchBusy = false;
  let launchboxFetchError = '';
  let launchboxManualUrl = '';
  let launchboxTitleSuggestions: Array<{ title: string; platform: string; launchbox_url: string }> = [];
  let launchboxTitleSuggestionsOpen = false;
  let launchboxTitleSuggestionsBusy = false;
  let launchboxTitleSuggestionsTimer: ReturnType<typeof setTimeout> | null = null;
  let launchboxTitleSuggestionsRequestId = 0;
  let titleSuggestionsError = '';
  let titleSuggestionIndex = -1;
  let adminLookupRevision = 0;
  let musicFetchBusy = false;
  let musicFetchError = '';
  let musicAlbumSuggestions: Array<{ title: string; artist: string; album_id: number; cover: string }> = [];
  let musicAlbumSuggestionsOpen = false;
  let musicAlbumSuggestionsBusy = false;
  let musicAlbumSuggestionsTimer: ReturnType<typeof setTimeout> | null = null;
  let musicAlbumSuggestionsRequestId = 0;
  let priceAlternativesOpen = false;
  let priceAlternativesBusy = false;
  let priceAlternativesError = '';
  let priceAlternatives: Array<Record<string, any>> = [];
  let priceAlternativesKind: 'game' | 'music' = 'game';
  let manualPriceSource = '';
  let launchboxArtPickerOpen = false;
  let launchboxArtPickerBusy = false;
  let launchboxArtPickerError = '';
  let launchboxArtPickerStatus = '';
  let launchboxArtPickerField: GameArtField | null = null;
  let launchboxArtPickerSource: ArtPickerSource = 'launchbox';
  let launchboxArtOptions: string[] = [];
  let launchboxArtOptionsBySource: { discogs: string[]; deezer: string[] } = {
    discogs: [],
    deezer: [],
  };
  let bulkOpen = false;
  let bulkText = '';
  let bulkBusy = false;
  let bulkResults: BulkResultEntry[] = [];
  let bulkTotalCount = 0;
  let bulkProcessedCount = 0;
  let bulkProgressPercent = 0;
  let bulkStatusText = '';
  let bulkErrorText = '';
  let bulkResultsContext = '';
  let bulkAddWishlistBusy = false;
  let bulkAddWishlistResults: { title: string; status: 'success' | 'error'; message: string }[] = [];
  let bulkAddWishlistStatusText = '';
  let adminForm: AdminForm = emptyAdminForm();
  const GAME_PRICE_RUN_LIMIT = 15;
  const gamePriceAttempts = new Set<string>();
  let editableSystems: EditableSystem[] = [];
  let systemLoadState: 'loading' | 'ready' | 'error' = 'loading';
  let systemLoadGeneration = 0;
  let hasLoadedSystems = false;
  let editingSystemId: string | null = null;
  let editingSystemName = '';
  let editingSystemIcon = '';
  let editingSystemCaseType: '' | 'disc' | 'cartridge' | 'hybrid' = '';
  let newSystemName = '';
  let newSystemIcon = '';
  let newSystemCaseType: '' | 'disc' | 'cartridge' | 'hybrid' = '';
  let systemError = '';
  let systemLogoFetchBusy = false;
  let systemLogoFetchError = '';
  let adminListPage = 0;
  let adminListItemsPerPage = 10;
  let adminSearchQuery = '';
  let adminSearchCategory: Category | 'All' = 'All';
  let adminSearchPlatform: string | 'All' = 'All';

  let librarySearch = '';
  let librarySearchOpen = false;
  let librarySearchInput: HTMLInputElement | null = null;
  let libraryPlayersFilter: number | null = null;
  let playersDropdownOpen = false;
  let libraryStarFilter: number | null = null;
  let starDropdownOpen = false;
  let detailsManualRotateY = 0;
  let detailsDragActive = false;
  let detailsDragStartX = 0;
  let detailsRotateStartY = 0;
  let detailsSpinPaused = false;
  let detailsDragVelocity = 0;
  let detailsLastDragX = 0;
  let detailsLastDragAt = 0;
  let detailsBoostVelocity = 0;
  let detailsInertiaFrame: number | null = null;
  let detailsSpinPauseTimeout: ReturnType<typeof setTimeout> | null = null;

  let confirmOpen = false;
  let confirmMode: 'edit' | 'delete' | 'delete-system' = 'delete';
  let confirmItem: MediaItem | null = null;
  let confirmSystem: EditableSystem | null = null;
  let confirmWishlistKind: WishlistKind | null = null;
  let detailCombinedStarRating: number | null = null;
  let detailEditedStarRating: number | null = null;
  let detailInitialStarRating: number | null = null;
  let detailRatingStateKey = '';
  let detailRatingSaving = false;
  let detailRatingMessage = '';
  let detailPriceFetchBusy = false;
  let detailPriceFetchError = '';
  let detailPriceFetchStatus = '';
  let detailPriceFetchProgress = 0;
  let detailPriceExpanded = false;
  let localStarRatingOverrides: Record<string, number | null> = {};
  let detailRatingKey = '';
  let detailRatingDirty = false;
  let fetchToolsOpen = false;
  let pricingStatus: PricingStatus | null = null;
  let priceStaleDays = 30;
  let fetchToolsRunId = 0;
  let fetchToolsBusy = false;
  let fetchToolsCancelRequested = false;
  const createFetchToolState = (): FetchToolState => ({
    running: false,
    runningAction: null,
    processed: 0,
    total: 0,
    progress: 0,
    showProgress: false,
    statusText: '',
    errorText: '',
    updatedCount: 0,
    activity: [],
  });
  let fetchToolStates: Record<FetchToolKey, FetchToolState> = {
    gameArt: createFetchToolState(),
    gameDetails: createFetchToolState(),
    gamePrice: createFetchToolState(),
    musicArt: createFetchToolState(),
    musicDetails: createFetchToolState(),
    musicPrice: createFetchToolState(),
  };
  let fetchToolConsoleScopes: Record<FetchToolKey, string> = {
    gameArt: 'all',
    gameDetails: 'all',
    gamePrice: 'all',
    musicArt: 'all',
    musicDetails: 'all',
    musicPrice: 'all',
  };
  let detailPriceData: DetailPriceData = { entries: [], owned: null, source: '', estimate: false, basis: 'asking' };

  function combinedStarRating(item: MediaItem): number | null {
    return item.star_rating ?? null;
  }

  $: isAdmin = adminToken.length > 0;
  $: bulkSection = libraryAdminTab === 'wishlists' ? wishlistAdminSection : libraryAdminTab;
  $: availableConsoles = buildConsoleList(allMedia, editableSystems);
  $: unmatchedGamePlatforms = findUnmatchedGamePlatforms(editableSystems, allMedia, gameWishlist);
  $: activeConsoleSource = libraryView === 'wishlist' ? consoleWishlist : availableConsoles;
  $: activeConsole = availableConsoles[0] ?? fallbackConsoles[0];
  $: activeWishlistConsole = activeConsoleSource[0] ?? null;
  $: detailItem = selectedWishlistItem ?? selectedItem;
  $: detailCombinedStarRating = detailItem ? combinedStarRating(detailItem) : null;
  $: detailIsWishlist = selectedWishlistItem !== null;
  $: detailRatingKey = detailItem
    ? detailIsWishlist && selectedWishlistItem
      ? `wishlist-${selectedWishlistItem.wishlistKind}-${selectedWishlistItem.wishlistId}`
      : `media-${detailItem.id}`
    : '';
  $: if (detailRatingKey !== detailRatingStateKey) {
    detailRatingStateKey = detailRatingKey;
    detailEditedStarRating = detailCombinedStarRating;
    detailInitialStarRating = detailCombinedStarRating;
    detailRatingSaving = false;
    detailRatingMessage = '';
    detailPriceFetchBusy = false;
    detailPriceFetchError = '';
    detailPriceFetchStatus = '';
    detailPriceFetchProgress = 0;
    priceAlternativesOpen = false;
    priceAlternativesBusy = false;
    priceAlternativesError = '';
    priceAlternatives = [];
  }
  $: detailRatingDirty = detailEditedStarRating !== detailInitialStarRating;
  $: detailPriceData = parseDetailPriceData(detailItem);
  $: consoleHeaderSelection = hoveredConsole ?? (stage === 'console' ? selectedConsole : null);
  $: consoleHeaderOption = availableConsoles.find((item) => item.name === consoleHeaderSelection) ?? null;
  $: if (stage !== 'console') {
    hoveredConsole = null;
    consoleHeaderIdleVisible = true;
    consoleHeaderHoverVisible = false;
    if (consoleHeaderSwapTimeout) clearTimeout(consoleHeaderSwapTimeout);
    consoleHeaderSwapTimeout = null;
  }
  $: totalGameLibraryCount = collectionOverview?.totalGames ?? 0;
  $: totalConsoleWishlistCount = consoleWishlist.length;
  $: consoleOverviewStatus = libraryView === 'wishlist' || overviewLoadState === 'ready'
    ? ''
    : overviewLoadState === 'loading' ? 'LOADING COLLECTION...' : 'COLLECTION UNAVAILABLE';
  $: consoleLibraryCountLabel = consoleOverviewStatus || (libraryView === 'wishlist'
    ? `${totalConsoleWishlistCount} ${totalConsoleWishlistCount === 1 ? 'Console' : 'Consoles'} on Wish List`
    : `${totalGameLibraryCount} ${totalGameLibraryCount === 1 ? 'Game' : 'Games'} in Library`);
  $: hoveredConsoleGameCount = hoveredConsole
    ? (libraryView === 'wishlist'
      ? gameWishlist.filter((item) => item.platform === hoveredConsole).length
      : collectionOverview?.platformCounts.find((entry) => entry.platform === hoveredConsole)?.count ?? 0)
    : stage === 'console' && selectedConsole
      ? (libraryView === 'wishlist'
        ? gameWishlist.filter((item) => item.platform === selectedConsole).length
        : collectionOverview?.platformCounts.find((entry) => entry.platform === selectedConsole)?.count ?? 0)
      : null;
  $: hoveredConsoleCountLabel = consoleOverviewStatus || (hoveredConsoleGameCount !== null
    ? libraryView === 'wishlist'
      ? `${hoveredConsoleGameCount} ${hoveredConsoleGameCount === 1 ? 'Item' : 'Items'} ON WISH LIST`
      : `${hoveredConsoleGameCount} ${hoveredConsoleGameCount === 1 ? 'Game' : 'Games'} IN LIBRARY`
    : consoleLibraryCountLabel);
  $: itemsPerPage = viewportWidth <= 420 ? 4 : viewportWidth <= 640 ? 6 : 15;
  $: consolePageItems = activeConsoleSource.slice(page * itemsPerPage, page * itemsPerPage + itemsPerPage);
  $: consoleTotalPages = Math.ceil(Math.max(1, activeConsoleSource.length) / itemsPerPage);
  $: currentItems = pagedItems();
  $: libraryEntries = libraryView === 'owned' ? collectionIndex : media;
  $: totalPages = Math.ceil(libraryEntries.length / itemsPerPage);
  $: libraryCountLabel = category === 'Music'
    ? `${libraryEntries.length} ${libraryEntries.length === 1 ? 'Album' : 'Albums'} ${libraryView === 'wishlist' ? 'on Wish List' : 'in Library'}`
    : `${libraryEntries.length} ${libraryEntries.length === 1 ? 'Game' : 'Games'} ${libraryView === 'wishlist' ? 'on' : 'in'} ${(selectedConsole ?? activeConsole.name)} ${libraryView === 'wishlist' ? 'Wish List' : 'Library'}`;
  $: libraryCountCopy = libraryLoading
    ? 'LOADING LIBRARY...'
    : libraryLoadError
      ? 'LIBRARY UNAVAILABLE'
      : category === 'Music'
        ? libraryView === 'wishlist'
          ? `${libraryEntries.length} ${libraryEntries.length === 1 ? 'ALBUM' : 'ALBUMS'} IN WISH LIST`
          : `${libraryEntries.length} ${libraryEntries.length === 1 ? 'ALBUM' : 'ALBUMS'} IN LIBRARY`
        : libraryView === 'wishlist'
          ? `${libraryEntries.length} ${libraryEntries.length === 1 ? 'GAME' : 'GAMES'} IN WISH LIST`
          : `${libraryEntries.length} ${libraryEntries.length === 1 ? 'GAME' : 'GAMES'} IN LIBRARY`;
  $: consoleCountCopy = consoleOverviewStatus || (libraryView === 'wishlist'
    ? `${totalConsoleWishlistCount} ${totalConsoleWishlistCount === 1 ? 'CONSOLE' : 'CONSOLES'} ON WISH LIST`
    : `${totalGameLibraryCount} ${totalGameLibraryCount === 1 ? 'GAME' : 'GAMES'} IN LIBRARY`);
  $: wishlistToggleContextLabel = stage === 'console'
    ? `CONSOLE ${libraryView === 'wishlist' ? 'WISH LIST' : 'LIBRARY'}`
    : `${(category ?? 'Games').toUpperCase()} ${libraryView === 'wishlist' ? 'WISH LIST' : 'LIBRARY'}`;
  $: adminConsoleOptions = (availableConsoles.length ? availableConsoles : fallbackConsoles).map((item) => item.name);
  $: adminGameGenreOptions = buildGameGenreOptions(allMedia);
  $: adminMusicGenreOptions = buildMusicGenreOptions(allMedia);
  $: adminPublisherOptions = buildPublisherOptions(allMedia);
  $: adminPlayerOptions = [1, 2, 3, 4, 5, 6, 7, 8];
  $: adminFilteredMedia = allMedia.filter((item) => {
    if (adminSearchQuery.trim() && !item.title.toLowerCase().includes(adminSearchQuery.toLowerCase().trim())) return false;
    if (adminSearchCategory !== 'All' && item.category !== adminSearchCategory) return false;
    if (adminSearchPlatform !== 'All' && item.platform !== adminSearchPlatform) return false;
    return true;
  });
  $: adminWishlistGameItems = gameWishlist.filter((item) => {
    if (adminSearchQuery.trim() && !item.title.toLowerCase().includes(adminSearchQuery.toLowerCase().trim())) return false;
    if (adminSearchPlatform !== 'All' && item.platform !== adminSearchPlatform) return false;
    return true;
  });
  $: adminWishlistMusicItems = musicWishlist.filter((item) => {
    if (adminSearchQuery.trim() && !item.title.toLowerCase().includes(adminSearchQuery.toLowerCase().trim())) return false;
    return true;
  });
  $: adminWishlistConsoleItems = consoleWishlist.filter((item) => {
    if (adminSearchQuery.trim() && !item.name.toLowerCase().includes(adminSearchQuery.toLowerCase().trim())) return false;
    return true;
  });
  $: activeAdminWishlistItems = wishlistAdminSection === 'console'
    ? adminWishlistConsoleItems
    : wishlistAdminSection === 'games'
      ? adminWishlistGameItems
      : adminWishlistMusicItems;
  $: adminActiveTotalPages = libraryAdminTab === 'wishlists'
    ? Math.ceil(Math.max(1, activeAdminWishlistItems.length) / adminListItemsPerPage)
    : adminListTotalPages;
  $: if (adminListPage >= adminActiveTotalPages) adminListPage = Math.max(0, adminActiveTotalPages - 1);
  $: activeAdminWishlistPageItems = activeAdminWishlistItems.slice(
    adminListPage * adminListItemsPerPage,
    (adminListPage + 1) * adminListItemsPerPage,
  );
  $: adminListTotalPages = Math.ceil(Math.max(1, adminFilteredMedia.length) / adminListItemsPerPage);
  $: if (adminListPage >= adminListTotalPages) adminListPage = Math.max(0, adminListTotalPages - 1);
  $: adminPagedMedia = adminFilteredMedia.slice(
    adminListPage * adminListItemsPerPage,
    (adminListPage + 1) * adminListItemsPerPage
  );
  $: detailsConsoleLogo = detailItem?.category === 'Games'
    ? availableConsoles.find((item) => item.name === (detailItem.platform ?? ''))?.logoImage ?? null
    : null;

  $: selectedLibraryConsole = (libraryView === 'wishlist'
    ? category === 'Games'
      ? availableConsoles.find((item) => item.name === (selectedConsole ?? activeConsole.name))
      : consoleWishlist.find((item) => item.name === (selectedConsole ?? activeWishlistConsole?.name ?? ''))
    : availableConsoles.find((item) => item.name === (selectedConsole ?? activeConsole.name))) ?? activeConsole;
  $: libraryHeaderLeft = category === 'Music'
    ? `Music ${libraryView === 'wishlist' ? 'Wish List' : 'Library'}`
    : selectedConsole ?? activeConsole.name;
  $: libraryHeaderRight = libraryCountLabel;
  $: selectedWishlistGameItems = gameWishlist.filter((item) => item.platform === (selectedConsole ?? activeConsole.name));
  $: wishlistConsoleGamesCostTotal = sumCollectionValue(gameWishlist);
  $: wishlistLibraryGamesCostTotal = sumCollectionValue(selectedWishlistGameItems);
  $: libraryCostTotal = libraryView === 'wishlist'
    ? category === 'Music'
      ? sumCollectionValue(musicWishlist)
      : wishlistLibraryGamesCostTotal
    : collectionIndex.reduce((total, item) => total + item.priceValue, 0);
  $: libraryCostLabel = `EST. VALUE ${
    libraryLoading ? 'LOADING' : libraryLoadError ? 'UNAVAILABLE' : formatCurrencyCompact(libraryCostTotal)
  }`;
  $: consoleOwnedGamesCostTotal = libraryView === 'wishlist'
    ? wishlistConsoleGamesCostTotal
    : collectionOverview?.cibTotal ?? 0;
  $: consoleOwnedGamesCostLabel = `EST. VALUE ${overviewLoadState !== 'ready'
    ? overviewLoadState === 'loading' ? 'LOADING' : 'UNAVAILABLE'
    : formatCurrencyCompact(consoleOwnedGamesCostTotal)}`;
  $: libraryGridKey = `${libraryView}-${category ?? ''}-${selectedConsole ?? ''}-${librarySearch.trim().toLowerCase()}-${libraryPlayersFilter ?? 'all'}-${libraryStarFilter ?? 'all'}-${page}`;
  $: libraryHasFilters = !!librarySearch.trim() || libraryPlayersFilter !== null || libraryStarFilter !== null;
  $: selectedCategory = { category: category ?? 'Games', platform: selectedConsole ?? activeConsole.name };
  $: sortedOwnedMedia = [...collectionIndex].sort((a, b) => a.title.localeCompare(b.title));
  $: sortedWishlistMedia = libraryView === 'wishlist' ? [...media].sort((a, b) => a.title.localeCompare(b.title)) : [];
  $: sortedMedia = libraryView === 'owned' ? sortedOwnedMedia : sortedWishlistMedia;
  $: filteredMedia = (() => {
    const q = librarySearch.trim().toLowerCase();
    let result: (MediaItem | CollectionIndexItem)[] = sortedMedia;
    if (q) {
      result = result.filter((item) => matchesLibrarySearch(item, q));
    }
    if (libraryPlayersFilter !== null) {
      result = result.filter((item) => (item.players ?? 0) >= libraryPlayersFilter!);
    }
    if (libraryStarFilter !== null) {
      result = result.filter((item) => {
        const key = String(item.id);
        const combined = 'priceValue' in item && key in localStarRatingOverrides
          ? normalizeStarRating(localStarRatingOverrides[key])
          : item.star_rating;
        return combined !== null && combined >= libraryStarFilter!;
      });
    }
    return result;
  })();
  $: filteredTotalPages = Math.ceil(Math.max(1, filteredMedia.length) / itemsPerPage);
  $: desiredIndexPage = libraryView === 'owned'
    ? filteredMedia.slice(page * itemsPerPage, (page + 1) * itemsPerPage) as CollectionIndexItem[]
    : [];
  $: desiredPageKey = desiredIndexPage.map((item) => item.id).join(',');
  $: if (stage === 'library' && libraryView === 'owned' && collectionIndexReady
    && !libraryLoading && !libraryLoadError && desiredPageKey !== visiblePageKey) {
    void loadVisiblePage(desiredIndexPage, desiredPageKey);
  }
  $: displayedMedia = libraryView === 'wishlist'
    ? filteredMedia.slice(page * itemsPerPage, (page + 1) * itemsPerPage) as MediaItem[]
    : desiredPageKey === visiblePageKey ? media : [];
  $: activeStageTotalPages = stage === 'console'
    ? consoleTotalPages
    : stage === 'library'
      ? filteredTotalPages
      : totalPages;
  $: if (!libraryLoading && page >= activeStageTotalPages) page = Math.max(0, activeStageTotalPages - 1);
  $: availablePlayerCounts = [...new Set(
    libraryEntries.filter((i) => i.players != null).map((i) => i.players as number)
  )].sort((a, b) => a - b);
  $: if (selectedItem?.id != null) {
    const refreshedSelectedItem = allMedia.find((item) => item.id === selectedItem?.id) ?? null;
    if (refreshedSelectedItem && refreshedSelectedItem !== selectedItem) {
      selectedItem = refreshedSelectedItem;
    }
  }
  $: if (stage !== 'library') {
    librarySearchOpen = false;
    playersDropdownOpen = false;
    starDropdownOpen = false;
  }
  $: if (stage !== 'details') {
    detailsDragActive = false;
    detailsSpinPaused = false;
    detailsManualRotateY = 0;
    detailsDragVelocity = 0;
    detailsBoostVelocity = 0;
    if (detailsInertiaFrame !== null) {
      cancelAnimationFrame(detailsInertiaFrame);
      detailsInertiaFrame = null;
    }
    if (detailsSpinPauseTimeout) {
      clearTimeout(detailsSpinPauseTimeout);
      detailsSpinPauseTimeout = null;
    }
  }

  function startDetailsInertia() {
    if (detailsInertiaFrame !== null) {
      cancelAnimationFrame(detailsInertiaFrame);
      detailsInertiaFrame = null;
    }

    let lastAt = performance.now();
    const step = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastAt) / 1000));
      lastAt = now;

      detailsManualRotateY += detailsBoostVelocity * dt;

      const decel = 260;
      if (detailsBoostVelocity > 0) {
        detailsBoostVelocity = Math.max(0, detailsBoostVelocity - decel * dt);
      } else {
        detailsBoostVelocity = Math.min(0, detailsBoostVelocity + decel * dt);
      }

      if (Math.abs(detailsBoostVelocity) > 2) {
        detailsInertiaFrame = requestAnimationFrame(step);
      } else {
        detailsBoostVelocity = 0;
        detailsInertiaFrame = null;
      }
    };

    detailsInertiaFrame = requestAnimationFrame(step);
  }

  function scheduleDetailsSpinResume() {
    if (detailsSpinPauseTimeout) {
      clearTimeout(detailsSpinPauseTimeout);
    }
    detailsSpinPauseTimeout = setTimeout(() => {
      detailsSpinPaused = false;
      detailsSpinPauseTimeout = null;
    }, 850);
  }

  function beginDetailsRotate(event: PointerEvent) {
    if (event.button !== 0) return;
    const target = event.currentTarget as HTMLElement | null;
    target?.setPointerCapture(event.pointerId);

    if (detailsInertiaFrame !== null) {
      cancelAnimationFrame(detailsInertiaFrame);
      detailsInertiaFrame = null;
    }
    detailsBoostVelocity = 0;

    if (detailsSpinPauseTimeout) {
      clearTimeout(detailsSpinPauseTimeout);
      detailsSpinPauseTimeout = null;
    }

    detailsDragActive = true;
    detailsSpinPaused = true;
    detailsDragStartX = event.clientX;
    detailsRotateStartY = detailsManualRotateY;
    detailsLastDragX = event.clientX;
    detailsLastDragAt = performance.now();
    detailsDragVelocity = 0;
  }

  function trackDetailsRotate(event: PointerEvent) {
    if (!detailsDragActive) return;
    const deltaX = event.clientX - detailsDragStartX;
    detailsManualRotateY = detailsRotateStartY + (deltaX * 0.45);

    const now = performance.now();
    const dtMs = Math.max(1, now - detailsLastDragAt);
    const deltaSinceLast = event.clientX - detailsLastDragX;
    const velocityDegPerSec = (deltaSinceLast * 0.45) / (dtMs / 1000);
    detailsDragVelocity = detailsDragVelocity * 0.65 + velocityDegPerSec * 0.35;
    detailsLastDragX = event.clientX;
    detailsLastDragAt = now;
  }

  function endDetailsRotate(event: PointerEvent) {
    if (!detailsDragActive) return;
    detailsDragActive = false;

    const target = event.currentTarget as HTMLElement | null;
    if (target?.hasPointerCapture(event.pointerId)) {
      target.releasePointerCapture(event.pointerId);
    }

    const releaseVelocity = Math.max(-900, Math.min(900, detailsDragVelocity));
    if (Math.abs(releaseVelocity) > 24) {
      detailsSpinPaused = false;
      detailsBoostVelocity = releaseVelocity;
      startDetailsInertia();
    } else {
      scheduleDetailsSpinResume();
    }
  }

  function openEditConfirm(item: MediaItem, fromDetails = false) {
    if (fromDetails) {
      detailsEditMode = true;
      startEditItem(item);
      return;
    }
    confirmMode = 'edit';
    confirmItem = item;
    confirmOpen = true;
  }

  function openDeleteConfirm(item: MediaItem) {
    confirmMode = 'delete';
    confirmItem = item;
    confirmSystem = null;
    confirmOpen = true;
  }

  function openDeleteSystemConfirm(system: EditableSystem) {
    confirmMode = 'delete-system';
    confirmSystem = system;
    confirmItem = null;
    confirmOpen = true;
  }

  function closeConfirm() {
    confirmOpen = false;
    confirmItem = null;
    confirmSystem = null;
  }

  async function confirmAction() {
    const item = confirmItem;
    const system = confirmSystem;
    const mode = confirmMode;

    if (mode === 'delete-system') {
      if (!system) {
        console.error('Cannot delete a system without a selected system.');
        return;
      }
      closeConfirm();
      await removeSystem(system.id);
      return;
    }

    if (!item) {
      console.error('Cannot confirm an item action without a selected item.');
      return;
    }
    closeConfirm();

    if (mode === 'edit') {
      startEditItem(item);
      return;
    }

    await deleteAdminItem(item);
  }

  async function toggleLibrarySearch() {
    if (librarySearchOpen && !librarySearch.trim()) {
      librarySearchOpen = false;
      return;
    }
    librarySearchOpen = true;
    await tick();
    librarySearchInput?.focus();
  }

  function collapseSearchIfEmpty() {
    if (!librarySearch.trim()) {
      librarySearchOpen = false;
    }
  }

  function emptyWishlistSystemForm(): WishlistSystemForm {
    return {
      id: null,
      name: '',
      shortName: '',
      logo: '',
      logoImage: null,
      caseType: '',
      appearancePreset: '',
    };
  }

  function createWishlistId(prefix: WishlistKind) {
    return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  }

  function createWishlistMediaId() {
    return -Math.floor(Date.now() + Math.random() * 1_000_000);
  }

  function validateWishlistItems<T>(parsed: unknown, kind: WishlistKind): T[] {
    if (!Array.isArray(parsed)) throw new Error('Stored wish list is not an array.');
    const ids = new Set<string>();
    for (const item of parsed) {
      if (!item || typeof item !== 'object' || typeof item.wishlistId !== 'string'
        || !item.wishlistId.trim() || ids.has(item.wishlistId)
        || typeof (kind === 'console' ? item.name : item.title) !== 'string') {
        throw new Error('Wish list contains an invalid entry or duplicate ID.');
      }
      ids.add(item.wishlistId);
    }
    return parsed as T[];
  }

  function wishlistStorageKey(kind: WishlistKind) {
    return kind === 'console' ? CONSOLE_WISHLIST_KEY : kind === 'games' ? GAME_WISHLIST_KEY : MUSIC_WISHLIST_KEY;
  }

  function readWishlistStorage<T>(kind: WishlistKind): T[] {
    if (unreadableWishlistStorage[kind]) throw new Error(unreadableWishlistStorage[kind]);
    try {
      const stored = localStorage.getItem(wishlistStorageKey(kind));
      return stored === null ? [] : validateWishlistItems<T>(JSON.parse(stored), kind);
    } catch (error) {
      console.error(`Could not read the ${kind} wish list safely:`, error);
      unreadableWishlistStorage = {
        ...unreadableWishlistStorage,
        [kind]: `The stored ${kind} wish list cannot be read safely and has not been overwritten. Back up browser site data, restore a valid list, and reload. Copy any unsaved edits before reloading.`,
      };
      throw new Error(unreadableWishlistStorage[kind]);
    }
  }

  function assertWishlistStorageReadable(kind: WishlistKind) {
    readWishlistStorage(kind);
  }

  function applyConsoleWishlistDocument(document: LocalWishlistDocument<WishlistSystemItem>) {
    if (document.revision < localWishlistRevisions.console) return;
    localWishlistRevisions = { ...localWishlistRevisions, console: document.revision };
    consoleWishlist = document.items;
    consoleWishlistConflicts = document.conflicts;
    consoleServerConflicts = document.serverConflicts;
  }

  function applyMusicWishlistDocument(document: LocalWishlistDocument<WishlistMediaItem>) {
    if (document.revision < localWishlistRevisions.music) return;
    localWishlistRevisions = { ...localWishlistRevisions, music: document.revision };
    musicWishlist = document.items;
    musicWishlistConflicts = document.conflicts;
    musicServerConflicts = document.serverConflicts;
    if (libraryView === 'wishlist' && category === 'Music') media = [...musicWishlist];
  }

  async function runLocalWishlistOperation<T extends LocalWishlistEntry, R>(
    kind: 'console' | 'music',
    operation: () => Promise<{ document: LocalWishlistDocument<T>; result: R }>,
    applyDocument: (document: LocalWishlistDocument<T>) => void,
    initializing = false,
  ): Promise<R> {
    if (!initializing && !localWishlistReady[kind]) throw new Error('Wish list storage is not ready.');
    try {
      assertWishlistStorageReadable(kind);
      const { document, result } = await operation();
      applyDocument(document);
      localWishlistReady = { ...localWishlistReady, [kind]: true };
      const { [kind]: _cleared, ...remaining } = localWishlistStorageErrors;
      localWishlistStorageErrors = remaining;
      return result;
    } catch (error) {
      console.error(`Could not coordinate the ${kind} wish list:`, error);
      localWishlistStorageErrors = {
        ...localWishlistStorageErrors,
        [kind]: `The ${kind} wish list could not be coordinated or saved. Keep this tab open and retry; cross-tab locking and browser storage must be available. Do not clear site data; back it up and copy drafts before restoring or reloading.`,
      };
      throw error;
    }
  }

  async function refreshLocalWishlist(kind: 'console' | 'music') {
    try {
      if (kind === 'console') {
        await runLocalWishlistOperation(kind, consoleWishlistStore.refresh, applyConsoleWishlistDocument, true);
      } else {
        await runLocalWishlistOperation(kind, musicWishlistStore.refresh, applyMusicWishlistDocument, true);
      }
      requestLocalWishlistSync(kind);
    } catch {
      // The operation has already exposed the storage error.
    }
  }

  function changeConsoleWishlist(
    base: WishlistSystemItem | null, proposed: WishlistSystemItem | null,
    retainChanged = false, proceed?: () => boolean,
  ) {
    const wishlistId = proposed?.wishlistId ?? base?.wishlistId;
    if (!wishlistId) throw new Error('A console wish-list ID is required.');
    return runLocalWishlistOperation('console',
      () => consoleWishlistStore.change({ wishlistId, base, proposed }, retainChanged, proceed),
      applyConsoleWishlistDocument).then((result) => {
        requestLocalWishlistSync('console');
        return result;
      });
  }

  function changeMusicWishlist(
    base: WishlistMediaItem | null, proposed: WishlistMediaItem | null,
    retainChanged = false, proceed?: () => boolean,
  ) {
    const wishlistId = proposed?.wishlistId ?? base?.wishlistId;
    if (!wishlistId) throw new Error('A music wish-list ID is required.');
    return runLocalWishlistOperation('music',
      () => musicWishlistStore.change({ wishlistId, base, proposed }, retainChanged, proceed),
      applyMusicWishlistDocument).then((result) => {
        requestLocalWishlistSync('music');
        return result;
      });
  }

  async function resolveLocalWishlistConflict(kind: 'console' | 'music', id: string, keepProposed: boolean) {
    try {
      const result = kind === 'console'
        ? await runLocalWishlistOperation(kind, () => consoleWishlistStore.resolve(id, keepProposed), applyConsoleWishlistDocument)
        : await runLocalWishlistOperation(kind, () => musicWishlistStore.resolve(id, keepProposed), applyMusicWishlistDocument);
      adminError = result === 'changed' ? 'The current entry changed again. Compare the updated versions before deciding.' : '';
      adminMessage = result === 'resolved' ? 'Wish list conflict resolved.' : '';
      requestLocalWishlistSync(kind);
    } catch (error) {
      console.error('Could not resolve local wish list conflict:', error);
    }
  }

  async function fetchSyncedWishlist(path: string, init?: RequestInit): Promise<{ response: Response; data: unknown }> {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(apiPath(path), { ...init, signal: controller.signal });
      const data: unknown = response.ok || response.status === 409 ? await response.json() : null;
      return { response, data };
    } finally {
      window.clearTimeout(timeout);
    }
  }

  async function synchronizeLocalWishlist<T extends LocalWishlistEntry>(
    kind: 'console' | 'music',
    store: ReturnType<typeof createLocalWishlistStore<T>>,
    applyDocument: (document: LocalWishlistDocument<T>) => void,
  ) {
    if (!navigator.locks) throw new Error('Cross-tab locking is unavailable.');
    await navigator.locks.request(`${store.key}-server-sync`, async () => {
      const { response, data } = await fetchSyncedWishlist(`/api/wishlist/synced/${kind}`);
      if (!response.ok) throw new Error(`Wish list load failed (${response.status}).`);
      const records = store.validateServerRecords(data);
      const remote = new Map(records.map((record) => [record.wishlistId, record]));
      let document = (await store.refresh()).document;
      applyDocument(document);
      const ids = new Set([
        ...document.items.map((item) => item.wishlistId), ...document.deleted,
        ...document.synced.map((entry) => entry.wishlistId), ...remote.keys(),
      ]);
      for (const id of ids) {
        const reconciled = await store.reconcileServer(id, remote.get(id) ?? null, Boolean(adminToken));
        document = reconciled.document;
        applyDocument(document);
        const change = reconciled.result;
        if (!change || !adminToken) continue;
        const token = adminToken;
        const { response: write, data: payload } = await fetchSyncedWishlist(`/api/wishlist/synced/${kind}/changes`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify(change),
        });
        if (write.status === 401) {
          if (adminToken === token) {
            adminToken = '';
            localStorage.removeItem('ps2-admin-token');
          }
          throw new Error('Admin session expired.');
        }
        if (write.status === 409) {
          if (!payload || typeof payload !== 'object' || !('detail' in payload)) {
            throw new Error('Invalid server wish-list conflict.');
          }
          const [current] = store.validateServerRecords([payload.detail]);
          if (current.wishlistId !== id) throw new Error('Server wish-list ID does not match.');
          const conflict = await store.reconcileServer(id, current, false);
          document = conflict.document;
          applyDocument(document);
          continue;
        }
        if (!write.ok) throw new Error(`Wish list sync failed (${write.status}).`);
        if (!payload || typeof payload !== 'object' || !('status' in payload) || payload.status !== 'applied') {
          throw new Error('Invalid server wish-list acknowledgement.');
        }
        const [saved] = store.validateServerRecords([payload]);
        if (saved.wishlistId !== id || saved.revision <= change.baseRevision
          || !sameWishlistValue(saved.item, change.item)) {
          throw new Error('Server wish-list acknowledgement does not match the submitted change.');
        }
        const acknowledged = await store.acknowledgeServer(saved, change.item);
        document = acknowledged.document;
        applyDocument(document);
        if (!sameWishlistValue(document.items.find((item) => item.wishlistId === id) ?? null, change.item)) {
          localWishlistSyncRequested[kind] = true;
        }
      }
      const pending = document.deleted.length > 0 || document.items.some((item) => {
        const base = document.synced.find((entry) => entry.wishlistId === item.wishlistId);
        return !base || !sameWishlistValue(base.item, item);
      });
      const { [kind]: _cleared, ...remaining } = localWishlistSyncErrors;
      localWishlistSyncErrors = !adminToken && pending
        ? { ...remaining, [kind]: `${kind} wish list changes are saved in this browser. Log in to sync them.` }
        : remaining;
    });
  }

  function requestLocalWishlistSync(kind: 'console' | 'music') {
    if (!localWishlistReady[kind]) return;
    if (localWishlistSyncing[kind]) {
      localWishlistSyncRequested[kind] = true;
      return;
    }
    localWishlistSyncing[kind] = true;
    void (async () => {
      try {
        do {
          localWishlistSyncRequested[kind] = false;
          if (kind === 'console') {
            await synchronizeLocalWishlist(kind, consoleWishlistStore, applyConsoleWishlistDocument);
          } else {
            await synchronizeLocalWishlist(kind, musicWishlistStore, applyMusicWishlistDocument);
          }
        } while (localWishlistSyncRequested[kind]);
      } catch (error) {
        console.error(`Could not sync the ${kind} wish list:`, error);
        localWishlistSyncErrors = {
          ...localWishlistSyncErrors,
          [kind]: `The ${kind} wish list could not be synced. Browser changes are preserved; retry when connected and logged in.`,
        };
      } finally {
        localWishlistSyncing[kind] = false;
      }
    })();
  }

  async function resolveServerWishlistConflict(kind: 'console' | 'music', id: string, keepProposed: boolean) {
    try {
      const result = kind === 'console'
        ? await runLocalWishlistOperation(kind, () => consoleWishlistStore.resolveServer(id, keepProposed), applyConsoleWishlistDocument)
        : await runLocalWishlistOperation(kind, () => musicWishlistStore.resolveServer(id, keepProposed), applyMusicWishlistDocument);
      adminError = result === 'changed' ? 'The local entry changed again. Compare the updated versions before deciding.' : '';
      adminMessage = result === 'resolved' ? 'Wish list conflict resolved.' : '';
      requestLocalWishlistSync(kind);
    } catch (error) {
      console.error('Could not resolve server wish list conflict:', error);
    }
  }

  function persistGameWishlist(baseOverrides: ReadonlyMap<string, WishlistMediaItem> = new Map()) {
    assertWishlistStorageReadable('games');
    const previous = new Map(persistedGameWishlist.map((item) => [item.wishlistId, item]));
    const current = new Map(gameWishlist.map((item) => [item.wishlistId, item]));
    for (const [id, base] of baseOverrides) {
      if (!gameWishlistUnsavedBases.has(id)) gameWishlistUnsavedBases.set(id, base);
    }
    gameWishlistGeneration += 1;
    try {
      for (const id of new Set([...previous.keys(), ...current.keys()])) {
        const base = gameWishlistUnsavedBases.get(id) ?? previous.get(id) ?? null;
        const item = current.get(id) ?? null;
        if (JSON.stringify(base) === JSON.stringify(item)) continue;
        const key = `${GAME_WISHLIST_CHANGE_PREFIX}${Date.now()}-${String(gameWishlistChangeSequence++).padStart(8, '0')}-${Math.random().toString(36).slice(2)}`;
        localStorage.setItem(key, JSON.stringify({ wishlistId: id, base, item } satisfies WishlistGameChange));
      }
      localStorage.setItem(GAME_WISHLIST_KEY, JSON.stringify(gameWishlist));
    } catch (error) {
      console.error('Could not save game wish list changes locally:', error);
      gameWishlistStorageError = 'Recent game wish list changes could not be saved in browser storage. Keep this tab open and free storage before retrying.';
      throw error;
    }
    persistedGameWishlist = gameWishlist.map((item) => ({ ...item }));
    gameWishlistStorageError = '';
    gameWishlistUnsavedBases = new Map();
    void syncGameWishlistToServer();
  }

  function retryGameWishlistStorage() {
    try {
      persistGameWishlist();
      adminError = '';
      adminMessage = 'Wish list changes saved locally.';
    } catch (error) {
      console.error('Could not retry saving game wish list changes:', error);
    }
  }

  function loadWishlistsFromStorage() {
    for (const kind of WISHLIST_KINDS) {
      try {
        if (kind === 'console') consoleWishlist = readWishlistStorage<WishlistSystemItem>(kind);
        else if (kind === 'games') gameWishlist = readWishlistStorage<WishlistMediaItem>(kind);
        else musicWishlist = readWishlistStorage<WishlistMediaItem>(kind);
      } catch (error) {
        console.error(`Could not load the ${kind} wish list:`, error);
      }
    }
    persistedGameWishlist = gameWishlist.map((item) => ({ ...item }));
  }

  function queuedGameWishlistChanges(): QueuedWishlistGameChange[] {
    const changes: QueuedWishlistGameChange[] = [];
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (!key?.startsWith(GAME_WISHLIST_CHANGE_PREFIX)) continue;
      const stored = localStorage.getItem(key);
      if (!stored) throw new Error('A pending game wish list change is missing.');
      const parsed: unknown = JSON.parse(stored);
      if (!parsed || typeof parsed !== 'object' || !('wishlistId' in parsed)
        || typeof parsed.wishlistId !== 'string' || !('base' in parsed) || !('item' in parsed)) {
        throw new Error('A pending game wish list change is invalid.');
      }
      changes.push({ key, change: parsed as WishlistGameChange });
    }
    return changes.sort((a, b) => a.key.localeCompare(b.key));
  }

  function applyQueuedGameWishlistChanges(items: WishlistMediaItem[], changes: QueuedWishlistGameChange[]) {
    let result = items;
    for (const { change } of changes) {
      result = result.filter((item) => item.wishlistId !== change.wishlistId);
      if (change.item) result = [change.item, ...result];
    }
    return result;
  }

  async function loadGameWishlistFromServer(): Promise<void> {
    if (gameWishlistStorageError || unreadableWishlistStorage.games) return;
    const generation = gameWishlistGeneration;
    try {
      const res = await fetch(apiPath('/api/wishlist/games'));
      if (!res.ok) throw new Error(`Wish list request failed (${res.status}).`);
      const serverItems = validateWishlistItems<WishlistMediaItem>(await res.json(), 'games');
      if (gameWishlistStorageError || unreadableWishlistStorage.games) return;
      if (generation !== gameWishlistGeneration) {
        void loadGameWishlistFromServer();
        return;
      }
      const serverIds = new Set(serverItems.map((i) => i.wishlistId));
      const localOnly = gameWishlist.filter((i) => !serverIds.has(i.wishlistId));
      const merged = applyQueuedGameWishlistChanges([...serverItems, ...localOnly], queuedGameWishlistChanges());
      assertWishlistStorageReadable('games');
      localStorage.setItem(GAME_WISHLIST_KEY, JSON.stringify(merged));
      gameWishlist = merged;
      persistedGameWishlist = gameWishlist.map((item) => ({ ...item }));
      gameWishlistLoadError = '';
    } catch (error) {
      console.error('Could not load game wish list:', error);
      gameWishlistLoadError = 'Could not load the server game wish list. Local items are preserved.';
    }
  }

  async function syncGameWishlistToServer(): Promise<void> {
    try {
      assertWishlistStorageReadable('games');
    } catch {
      return;
    }
    if (!adminToken) {
      try {
        if (queuedGameWishlistChanges().length) {
          gameWishlistSyncError = 'Game wish list changes are saved in this browser. Log in to sync them.';
        }
      } catch (error) {
        console.error('Could not read pending game wish list changes:', error);
        gameWishlistSyncError = 'Could not read pending game wish list changes in this browser.';
      }
      return;
    }
    if (gameWishlistSyncing) {
      gameWishlistSyncRequested = true;
      return;
    }
    gameWishlistSyncing = true;
    try {
      do {
        gameWishlistSyncRequested = false;
        gameWishlistSyncError = '';
        const blockedIds = new Set<string>();
        const changes = queuedGameWishlistChanges();
        for (const queued of changes) {
          if (!adminToken || blockedIds.has(queued.change.wishlistId)) continue;
          const serialized = JSON.stringify(queued.change);
          if (localStorage.getItem(queued.key) !== serialized) continue;
          const response = await fetch(apiPath('/api/wishlist/games/changes/apply'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + adminToken },
            body: serialized,
          });
          if (localStorage.getItem(queued.key) !== serialized) continue;
          if (response.status === 401) {
            adminToken = '';
            localStorage.removeItem('ps2-admin-token');
            gameWishlistSyncError = 'Your admin session expired. Log in to sync the game wish list changes saved in this browser.';
            return;
          } else if (response.status === 409) {
            const payload: unknown = await response.json();
            if (!payload || typeof payload !== 'object' || !('detail' in payload)
              || !payload.detail || typeof payload.detail !== 'object' || !('current' in payload.detail)) {
              throw new Error('Invalid wish list conflict response.');
            }
            const current = payload.detail.current === null
              ? null : validateWishlistItems<WishlistMediaItem>([payload.detail.current], 'games')[0];
            if (current && current.wishlistId !== queued.change.wishlistId) {
              throw new Error('Wish list conflict response has the wrong ID.');
            }
            if (localStorage.getItem(queued.key) !== serialized) continue;
            blockedIds.add(queued.change.wishlistId);
            gameWishlistConflicts = [
              ...gameWishlistConflicts.filter((conflict) => conflict.key !== queued.key),
              { ...queued, current },
            ];
          } else if (!response.ok) {
            throw new Error(`Wish list sync failed (${response.status}).`);
          } else {
            const result = await response.json() as { status?: string; item?: { wishlistId?: string } | null };
            if (result.status !== 'applied'
              || (queued.change.item === null ? result.item !== null : result.item?.wishlistId !== queued.change.wishlistId)) {
              throw new Error('Invalid wish list sync response.');
            }
            if (localStorage.getItem(queued.key) !== serialized) continue;
            localStorage.removeItem(queued.key);
            gameWishlistGeneration += 1;
            gameWishlistConflicts = gameWishlistConflicts.filter((conflict) => conflict.key !== queued.key);
          }
        }
      } while (gameWishlistSyncRequested);
    } catch (error) {
      console.error('Could not sync game wish list:', error);
      gameWishlistSyncError = 'Game wish list changes are saved in this browser but could not be synced. Retry when connected and logged in.';
    } finally {
      gameWishlistSyncing = false;
    }
  }

  function resolveGameWishlistConflict(conflict: WishlistGameConflict, keepMine: boolean) {
    try {
      assertWishlistStorageReadable('games');
    } catch {
      return;
    }
    const stored = localStorage.getItem(conflict.key);
    if (!stored || stored !== JSON.stringify(conflict.change)) {
      gameWishlistConflicts = gameWishlistConflicts.filter((entry) => entry.key !== conflict.key);
      void syncGameWishlistToServer();
      return;
    }
    if (keepMine) {
      localStorage.setItem(conflict.key, JSON.stringify({ ...conflict.change, base: conflict.current }));
    } else {
      localStorage.removeItem(conflict.key);
      const otherChanges = queuedGameWishlistChanges().filter(
        ({ change }) => change.wishlistId === conflict.change.wishlistId
      );
      const withoutItem = gameWishlist.filter((item) => item.wishlistId !== conflict.change.wishlistId);
      gameWishlist = applyQueuedGameWishlistChanges(
        conflict.current ? [conflict.current, ...withoutItem] : withoutItem, otherChanges
      );
      localStorage.setItem(GAME_WISHLIST_KEY, JSON.stringify(gameWishlist));
      persistedGameWishlist = gameWishlist.map((item) => ({ ...item }));
      if (selectedWishlistItem?.wishlistId === conflict.change.wishlistId) {
        selectedWishlistItem = gameWishlist.find((item) => item.wishlistId === conflict.change.wishlistId) ?? null;
      }
    }
    gameWishlistGeneration += 1;
    gameWishlistConflicts = gameWishlistConflicts.filter((entry) => entry.key !== conflict.key);
    void syncGameWishlistToServer();
  }

  function handleGameWishlistStorage(event: StorageEvent) {
    if (!event.key?.startsWith(GAME_WISHLIST_CHANGE_PREFIX)) return;
    gameWishlistGeneration += 1;
    gameWishlistConflicts = gameWishlistConflicts.filter((conflict) => localStorage.getItem(conflict.key) !== null);
  }

  function handleLocalWishlistStorage(event: StorageEvent) {
    if (event.key === null || event.key === CONSOLE_WISHLIST_KEY || event.key === consoleWishlistStore.key) {
      void refreshLocalWishlist('console');
    }
    if (event.key === null || event.key === MUSIC_WISHLIST_KEY || event.key === musicWishlistStore.key) {
      void refreshLocalWishlist('music');
    }
  }

  function normalizeStarRating(value: unknown): number | null {
    if (value === null || value === undefined || value === '') return null;
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return null;
    const rounded = Math.round(numeric);
    if (rounded < 1 || rounded > 5) return null;
    return rounded;
  }

  function loadLocalStarRatingOverrides() {
    const stored = localStorage.getItem(LOCAL_STAR_RATING_OVERRIDES_KEY);
    if (!stored) {
      localStarRatingOverrides = {};
      return;
    }
    try {
      const parsed = JSON.parse(stored) as Record<string, unknown>;
      localStarRatingOverrides = Object.fromEntries(
        Object.entries(parsed).map(([key, value]) => [key, normalizeStarRating(value)])
      );
    } catch {
      localStarRatingOverrides = {};
    }
  }

  function persistLocalStarRatingOverrides() {
    localStorage.setItem(LOCAL_STAR_RATING_OVERRIDES_KEY, JSON.stringify(localStarRatingOverrides));
  }

  function applyLocalStarRatingOverrides(items: MediaItem[]) {
    return items.map((item) => {
      const overrideKey = String(item.id);
      if (!(overrideKey in localStarRatingOverrides)) return item;
      return {
        ...item,
        star_rating: normalizeStarRating(localStarRatingOverrides[overrideKey]),
      };
    });
  }

  function updateLibraryItemStarRating(itemId: number, starRating: number | null) {
    allMedia = allMedia.map((item) => item.id === itemId ? { ...item, star_rating: starRating } : item);
    media = media.map((item) => item.id === itemId ? { ...item, star_rating: starRating } : item);
    if (selectedItem?.id === itemId) {
      selectedItem = { ...selectedItem, star_rating: starRating };
    }
  }

  async function updateWishlistItemStarRating(item: WishlistMediaItem, starRating: number | null) {
    const updated = { ...item, star_rating: starRating };
    if (item.wishlistKind === 'games') {
      gameWishlist = gameWishlist.map((entry) => entry.wishlistId === item.wishlistId ? { ...entry, star_rating: starRating } : entry);
      persistGameWishlist(new Map([[item.wishlistId, item]]));
    } else {
      const result = await changeMusicWishlist(item, updated);
      if (result === 'conflict') return false;
    }
    if (selectedWishlistItem === item) {
      selectedWishlistItem = updated;
      selectedItem = updated;
    }
    return true;
  }

  async function updateWishlistMediaItem(base: WishlistMediaItem, item: WishlistMediaItem) {
    if (item.wishlistKind === 'games') {
      gameWishlist = gameWishlist.map((entry) => entry.wishlistId === item.wishlistId ? item : entry);
      persistGameWishlist(new Map([[item.wishlistId, base]]));
      media = media.map((entry) => isWishlistMediaItem(entry) && entry.wishlistId === item.wishlistId ? item : entry);
    } else {
      const result = await changeMusicWishlist(base, item);
      if (result === 'conflict') return false;
    }
    if (selectedWishlistItem === base) {
      selectedWishlistItem = item;
      selectedItem = item;
    }
    return true;
  }

  function setDetailStarRating(n: number) {
    detailEditedStarRating = detailEditedStarRating === n ? null : n;
    detailRatingMessage = '';
  }

  function starDisplay(value: number | null, max = 5): string {
    return value == null ? '☆'.repeat(max) : renderStars(value, max);
  }

  function resetWishlistSystemForm() {
    wishlistEditingId = null;
    wishlistSystemForm = emptyWishlistSystemForm();
    wishlistConsoleEditBase = null;
  }

  function isWishlistMediaItem(item: MediaItem | null): item is WishlistMediaItem {
    return Boolean(item && 'wishlistId' in item && (item as WishlistMediaItem).wishlistKind);
  }

  function wishlistIconLabel(currentStage: Stage, view: LibraryView, currentCategory: Category | null) {
    if (currentStage === 'console') return view === 'wishlist' ? 'Show Console Library' : 'Show Console Wish List';
    if (currentCategory === 'Music') return view === 'wishlist' ? 'Show Music Library' : 'Show Music Wish List';
    return view === 'wishlist' ? 'Show Game Library' : 'Show Game Wish List';
  }

  function toggleDarkMode() {
    darkModeEnabled = !darkModeEnabled;
    localStorage.setItem(DARK_MODE_KEY, darkModeEnabled ? 'true' : 'false');
  }

  function darkModeToggleLabel() {
    return darkModeEnabled ? 'Disable dark mode' : 'Enable dark mode';
  }

  function switchLibraryView(nextView: LibraryView) {
    if (libraryView === nextView) return;
    libraryView = nextView;
    resetLibraryPage();
    librarySearch = '';
    librarySearchOpen = false;
    libraryPlayersFilter = null;
    playersDropdownOpen = false;
    libraryStarFilter = null;
    starDropdownOpen = false;
    selectedWishlistItem = null;
    selectedWishlistConsole = null;

    if (stage === 'library') {
      void loadMedia(category, selectedConsole);
    }
  }

  function toggleWishlistView() {
    switchLibraryView(libraryView === 'owned' ? 'wishlist' : 'owned');
  }

  function closeWishlistView() {
    switchLibraryView('owned');
  }

  function currentWishlistCollection(kind: WishlistKind) {
    if (kind === 'console') return consoleWishlist;
    if (kind === 'games') return gameWishlist;
    return musicWishlist;
  }

  async function removeWishlistItemById(
    kind: WishlistKind, wishlistId: string, baseItem?: WishlistSystemItem | WishlistMediaItem, retainChanged = false,
  ) {
    if (kind === 'console') {
      const base = baseItem?.wishlistKind === 'console'
        ? baseItem : consoleWishlist.find((item) => item.wishlistId === wishlistId);
      if (!base) return 'applied';
      const result = await changeConsoleWishlist(base, null, retainChanged);
      if (result !== 'applied') return result;
      if (selectedWishlistConsole?.wishlistId === wishlistId) selectedWishlistConsole = null;
      return result;
    }
    if (kind === 'games') {
      gameWishlist = gameWishlist.filter((item) => item.wishlistId !== wishlistId);
      persistGameWishlist(baseItem?.wishlistKind === 'games' ? new Map([[wishlistId, baseItem]]) : undefined);
    } else {
      const base = baseItem?.wishlistKind === 'music'
        ? baseItem : musicWishlist.find((item) => item.wishlistId === wishlistId);
      if (!base) return 'applied';
      const result = await changeMusicWishlist(base, null, retainChanged);
      if (result !== 'applied') return result;
    }
    if (selectedWishlistItem?.wishlistId === wishlistId) {
      selectedWishlistItem = null;
      selectedItem = null;
    }
    return 'applied';
  }

  function populateAdminFormFromWishlistItem(item: WishlistMediaItem) {
    adminContextItem = item;
    const isGames = item.category === 'Games';
    adminForm = {
      id: item.id,
      title: item.title,
      category: item.category === 'Music' ? 'Music' : 'Games',
      platform: item.platform ?? '',
      publishers: isGames ? splitDelimitedValues(item.publisher) : [],
      gameGenres: isGames ? splitDelimitedValues(item.genres ?? item.genre) : [],
      release_date: normalizeDateForInput(item.release_date) || (item.year_released ? `${item.year_released}-01-01` : ''),
      year_released: item.year_released ? String(item.year_released) : '',
      rating: normalizeGameRating(item.rating),
      players: item.players ? String(item.players) : '',
      cooperative: isGames ? (item.cooperative ?? 'No') : 'No',
      artist: item.artist ?? '',
      musicGenre: item.category === 'Music' ? (item.genres || item.genre) : '',
      tags: item.tags ?? '',
      cover_image: item.cover_image ?? null,
      spine_image: item.spine_image ?? null,
      disc_image: item.disc_image ?? null,
      notes: item.notes ?? '',
      starRating: item.star_rating ?? null,
      ownedEdition: item.owned_edition ?? '',
      manualPrices: {},
      forgetListing: false,
      priceSettings: {},
    };
    adminPublisherChoice = '';
    adminGameGenreChoice = '';
    adminMusicGenreChoice = '';
    adminCustomMusicGenre = '';
    launchboxManualUrl = '';
  }

  function openWishlistConsoleDetails(item: WishlistSystemItem) {
    selectedWishlistConsole = item;
    selectedWishlistItem = null;
    selectedItem = null;
  }

  function closeWishlistConsoleDetails() {
    selectedWishlistConsole = null;
  }

  function startEditWishlistMedia(item: WishlistMediaItem) {
    adminOpen = true;
    adminMode = 'library';
    libraryAdminTab = 'wishlists';
    wishlistAdminSection = item.wishlistKind;
    wishlistEditingId = item.wishlistId;
    wishlistCreating = false;
    populateAdminFormFromWishlistItem(item);
  }

  function startEditWishlistConsole(item: WishlistSystemItem) {
    adminOpen = true;
    adminMode = 'library';
    libraryAdminTab = 'wishlists';
    wishlistAdminSection = 'console';
    wishlistEditingId = item.wishlistId;
    wishlistCreating = false;
    wishlistConsoleEditBase = item;
    wishlistSystemForm = {
      id: item.id,
      name: item.name,
      shortName: item.shortName,
      logo: item.logo,
      logoImage: item.logoImage ?? null,
      caseType: (item.caseType as '' | 'disc' | 'cartridge' | 'hybrid') ?? '',
      appearancePreset: item.appearancePreset ?? '',
    };
  }

  function createMediaFormPayload(kind: 'games' | 'music', existing: MediaItem | null): Omit<MediaItem, 'id' | 'price_data_json' | 'price_last_fetched_at'> {
    const isGames = kind === 'games';
    const releaseDate = adminForm.release_date ? adminForm.release_date.trim() : '';
    const originalReleaseInput = existing
      ? normalizeDateForInput(existing.release_date) || (existing.year_released ? `${existing.year_released}-01-01` : '')
      : '';
    const preserveRelease = existing !== null && releaseDate === originalReleaseInput;
    const releaseYear = preserveRelease
      ? existing.year_released
      : releaseDate ? Number(releaseDate.slice(0, 4)) : (adminForm.year_released ? Number(adminForm.year_released) : null);
    const gameGenres = isGames ? normalizeSelectionValues(adminForm.gameGenres) : [];
    const musicGenres = isGames ? [] : splitDelimitedValues(adminForm.musicGenre);
    const publishers = isGames ? normalizeSelectionValues(adminForm.publishers) : [];
    const preserveGenres = existing !== null
      && JSON.stringify(isGames ? gameGenres : musicGenres) === JSON.stringify(splitDelimitedValues(existing.genres || existing.genre));
    const preservePublishers = isGames && existing !== null
      && JSON.stringify(publishers) === JSON.stringify(normalizeSelectionValues(splitDelimitedValues(existing.publisher)));
    return {
      title: existing && adminForm.title === existing.title
        ? existing.title : (isGames ? normalizeGameTitle(adminForm.title) : adminForm.title).trim(),
      category: isGames ? 'Games' : 'Music',
      platform: isGames ? adminForm.platform.trim() || null : existing?.platform ?? null,
      genre: preserveGenres ? existing.genre : (isGames ? gameGenres[0] : musicGenres[0]) ?? '',
      genres: preserveGenres ? existing.genres : combineSelectionValues(isGames ? gameGenres : musicGenres),
      year_released: releaseYear,
      release_date: preserveRelease ? existing.release_date : releaseDate || null,
      rating: isGames
        ? existing && adminForm.rating === normalizeGameRating(existing.rating) ? existing.rating : normalizeGameRating(adminForm.rating)
        : existing?.rating ?? null,
      players: isGames
        ? existing && adminForm.players === (existing.players ? String(existing.players) : '')
          ? existing.players : adminForm.players ? Number(adminForm.players) : null
        : existing?.players ?? null,
      cooperative: isGames
        ? existing && adminForm.cooperative === (existing.cooperative ?? 'No') ? existing.cooperative : adminForm.cooperative
        : existing?.cooperative ?? null,
      artist: isGames ? existing?.artist ?? null
        : existing && adminForm.artist === (existing.artist ?? '') ? existing.artist : adminForm.artist.trim() || null,
      publisher: isGames ? (preservePublishers ? existing.publisher : combineSelectionValues(publishers)) : existing?.publisher ?? null,
      format: existing?.format ?? null,
      region: existing?.region ?? null,
      cover_image: adminForm.cover_image ?? null,
      spine_image: adminForm.spine_image ?? null,
      disc_image: adminForm.disc_image ?? null,
      tags: existing && adminForm.tags === (existing.tags ?? '') ? existing.tags : adminForm.tags.trim() || null,
      notes: existing && adminForm.notes === (existing.notes ?? '') ? existing.notes : adminForm.notes.trim() || null,
      star_rating: adminForm.starRating,
    };
  }

  function createWishlistMediaPayload(kind: 'games' | 'music', priceData: { price_data_json?: string }): WishlistMediaItem {
    const existing = !wishlistCreating && isWishlistMediaItem(adminContextItem)
      && adminContextItem.wishlistId === wishlistEditingId && adminContextItem.wishlistKind === kind
      ? adminContextItem : null;
    return {
      ...createMediaFormPayload(kind, existing),
      id: adminForm.id ?? createWishlistMediaId(),
      wishlistId: wishlistCreating ? createWishlistId(kind) : wishlistEditingId ?? createWishlistId(kind),
      wishlistKind: kind,
      price_data_json: priceData.price_data_json ?? existing?.price_data_json ?? null,
      price_last_fetched_at: existing?.price_last_fetched_at ?? null,
      owned_edition: editionsFor(adminForm.category).some(({ id }) => id === adminForm.ownedEdition)
        ? adminForm.ownedEdition : null,
    };
  }

  async function saveWishlistMediaItem(kind: 'games' | 'music', continueAdding = false) {
    const wasCreating = wishlistCreating;
    const isEditingExisting = Boolean(wishlistEditingId) && !wishlistCreating;
    const priceData = editedPriceData(wishlistCreating || !isWishlistMediaItem(adminContextItem)
      ? null : adminContextItem.price_data_json);
    if (!priceData || barcodeProblem()) {
      adminError = barcodeProblem() || 'Enter prices as numbers, for example 24.99.';
      return;
    }
    const nextItem = createWishlistMediaPayload(kind, priceData);
    let conflict = false;
    if (kind === 'games') {
      gameWishlist = [nextItem, ...gameWishlist.filter((item) => item.wishlistId !== nextItem.wishlistId)];
      const base = isWishlistMediaItem(adminContextItem) && adminContextItem.wishlistId === nextItem.wishlistId
        ? new Map([[nextItem.wishlistId, adminContextItem]])
        : new Map<string, WishlistMediaItem>();
      try {
        persistGameWishlist(base);
      } catch (error) {
        if (gameWishlistStorageError || unreadableWishlistStorage.games) {
          wishlistEditingId = nextItem.wishlistId;
          wishlistCreating = false;
          adminContextItem = nextItem;
        }
        throw error;
      }
    } else {
      const base = !wishlistCreating && isWishlistMediaItem(adminContextItem)
        && adminContextItem.wishlistId === nextItem.wishlistId ? adminContextItem : null;
      if (isEditingExisting && !base) throw new Error('The original wish-list entry is unavailable.');
      conflict = await changeMusicWishlist(base, nextItem) === 'conflict';
    }
    wishlistEditingId = null;
    adminMessage = conflict ? 'Change saved for conflict review.' : isEditingExisting ? 'Wish list item updated.' : 'Wish list item added.';
    if (continueAdding && wasCreating) {
      startNewAdminMediaItem();
      adminMessage = 'Wish list item added. Ready for another.';
    } else {
      resetAdminForm(kind === 'music' ? 'Music' : 'Games');
    }
    if (libraryView === 'wishlist') {
      void loadMedia(category, selectedConsole);
    }
  }

  async function saveWishlistConsoleItem(continueAdding = false) {
    const name = wishlistSystemForm.name.trim();
    if (!name) {
      adminError = 'System name is required.';
      return;
    }
    const nextItem: WishlistSystemItem = {
      id: wishlistSystemForm.id ?? name.toLowerCase().replace(/\s+/g, '-'),
      wishlistId: wishlistCreating ? createWishlistId('console') : wishlistEditingId ?? createWishlistId('console'),
      wishlistKind: 'console',
      name,
      shortName: (wishlistSystemForm.shortName.trim() || name.slice(0, 3)).toUpperCase(),
      logo: (wishlistSystemForm.logo.trim() || name.slice(0, 3)).toUpperCase(),
      logoImage: wishlistSystemForm.logoImage ?? null,
      caseType: wishlistSystemForm.caseType || undefined,
      appearancePreset: wishlistSystemForm.appearancePreset.trim() || null,
    };
    const base = wishlistCreating ? null : wishlistConsoleEditBase;
    if (!wishlistCreating && !base) throw new Error('The original wish-list entry is unavailable.');
    const result = await changeConsoleWishlist(base, nextItem);
    wishlistEditingId = null;
    resetWishlistSystemForm();
    if (continueAdding && wishlistCreating) {
      wishlistCreating = true;
      wishlistEditingId = 'new';
      adminMessage = result === 'conflict'
        ? 'Change saved for conflict review. Ready for another.'
        : 'Console wish list item saved. Ready for another.';
      void focusAdminField('wishlist-console-name');
    } else {
      adminMessage = result === 'conflict' ? 'Change saved for conflict review.' : 'Console wish list item saved.';
    }
  }

  async function saveWishlistItem(continueAdding = false) {
    if (adminBusy) return;
    adminError = '';
    adminMessage = '';
    const section = wishlistAdminSection;
    if (section === 'console') {
      adminBusy = true;
      try {
        await saveWishlistConsoleItem(continueAdding);
      } catch (error) {
        console.error('Could not save console wish list item:', error);
        adminError = unreadableWishlistStorage.console || localWishlistStorageErrors.console || 'Could not save the console wish list item.';
      } finally {
        adminBusy = false;
      }
      return;
    }
    const isGames = wishlistAdminSection === 'games';
    if (!adminForm.title.trim()) {
      adminError = 'Title is required.';
      return;
    }
    if (isGames && !adminForm.platform.trim()) {
      adminError = 'Platform is required.';
      return;
    }
    if (isGames && adminForm.gameGenres.length === 0) {
      adminError = 'Select at least one genre for the game.';
      return;
    }
    if (!isGames && !adminForm.musicGenre.trim()) {
      adminError = 'Select a genre for the album.';
      return;
    }
    adminBusy = true;
    try {
      await saveWishlistMediaItem(isGames ? 'games' : 'music', continueAdding);
    } catch (error) {
      const message = isGames
        ? unreadableWishlistStorage.games || gameWishlistStorageError
        : unreadableWishlistStorage.music || localWishlistStorageErrors.music;
      console.error('Could not save wish list item:', error);
      adminError = message || 'Could not save the wish list item.';
    } finally {
      adminBusy = false;
    }
  }

  function wishlistMediaLibraryPayload(item: WishlistMediaItem): Omit<MediaItem, 'id'> {
    return {
      title: item.title,
      category: item.category,
      platform: item.platform,
      genre: item.genre,
      genres: item.genres,
      release_date: item.release_date,
      year_released: item.year_released,
      rating: item.rating,
      players: item.players,
      cooperative: item.cooperative,
      artist: item.artist,
      publisher: item.publisher,
      format: item.format,
      region: item.region,
      cover_image: item.cover_image,
      spine_image: item.spine_image,
      disc_image: item.disc_image,
      tags: item.tags,
      notes: item.notes,
      star_rating: item.star_rating,
      price_data_json: item.price_data_json,
      price_last_fetched_at: item.price_last_fetched_at,
      owned_edition: item.owned_edition ?? null,
    };
  }

  function wishlistConsoleLibraryPayload(item: WishlistSystemItem) {
    return {
      id: item.id,
      name: item.name,
      shortName: item.shortName,
      logo: item.logo,
      logoImageUrl: item.logoImage ?? '',
      caseType: item.caseType ?? undefined,
      appearancePreset: item.appearancePreset ?? undefined,
    };
  }

  function wishlistTransferTargetChanged(kind: WishlistKind, item: WishlistSystemItem | WishlistMediaItem) {
    const items = currentWishlistCollection(kind);
    if (JSON.stringify(items.find((entry) => entry.wishlistId === item.wishlistId)) !== JSON.stringify(item)) return true;
    return kind === 'games' && gameWishlistUnsavedBases.has(item.wishlistId);
  }

  function wishlistStorageIssue(kind: WishlistKind) {
    try {
      assertWishlistStorageReadable(kind);
    } catch {
      return unreadableWishlistStorage[kind] || 'Could not read wish list storage.';
    }
    if (kind === 'games') return gameWishlistStorageError;
    return localWishlistStorageErrors[kind] || (!localWishlistReady[kind] ? 'Wish list storage is not ready.' : '');
  }

  async function confirmWishlistMediaTransfer(response: Response) {
    const result: unknown = await response.json();
    if (!result || typeof result !== 'object' || !('id' in result)
      || typeof result.id !== 'number' || !Number.isSafeInteger(result.id)) {
      throw new Error('Invalid wish list transfer response.');
    }
  }

  async function confirmWishlistConsoleTransfer(response: Response) {
    const result: unknown = await response.json();
    if (!result || typeof result !== 'object' || !('id' in result)
      || typeof result.id !== 'string' || !result.id.trim()) {
      throw new Error('Invalid console transfer response.');
    }
  }

  async function addWishlistMediaToLibrary(item: WishlistMediaItem) {
    const transferKey = `${item.wishlistKind}:${item.wishlistId}`;
    if (adminBusy || bulkAddWishlistBusy || completedWishlistTransfers.has(transferKey)) return;
    if (!adminToken) {
      wishlistTransferError = { kind: item.wishlistKind, wishlistId: item.wishlistId, message: 'Login required.' };
      return;
    }
    const storageIssue = wishlistStorageIssue(item.wishlistKind);
    if (storageIssue) {
      wishlistTransferError = { kind: item.wishlistKind, wishlistId: item.wishlistId, message: storageIssue };
      return;
    }

    adminBusy = true;
    wishlistTransferError = null;
    adminError = '';
    adminMessage = '';
    try {
      const response = await fetch(apiPath('/api/wishlist/transfers/media'), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify({ wishlistId: item.wishlistId, wishlistKind: item.wishlistKind, item: wishlistMediaLibraryPayload(item) }),
      });
      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        wishlistTransferError = { kind: item.wishlistKind, wishlistId: item.wishlistId, message: 'Session expired. Log in again.' };
        return;
      }
      if (!response.ok) {
        wishlistTransferError = {
          kind: item.wishlistKind,
          wishlistId: item.wishlistId,
          message: response.status === 409
            ? 'This wish list entry was already transferred. Check the library before removing or retrying.'
            : response.status === 404
              ? 'The transfer endpoint is unavailable. Check the library and update the server before retrying.'
              : response.status >= 500
                ? 'Could not confirm the transfer. Check the library before retrying.'
                : 'Could not add wish list item to the library.',
        };
        return;
      }
      await confirmWishlistMediaTransfer(response);
      completedWishlistTransfers = new Set([...completedWishlistTransfers, transferKey]);
      if (item.wishlistKind === 'games' && wishlistTransferTargetChanged(item.wishlistKind, item)) {
        wishlistTransferError = {
          kind: item.wishlistKind,
          wishlistId: item.wishlistId,
          message: 'Added to the library, but the wish list changed during the transfer. Review it and the library before retrying.',
        };
        await Promise.all([loadAllMedia(), loadMedia(category, selectedConsole)]);
        return;
      }
      const removal = await removeWishlistItemById(item.wishlistKind, item.wishlistId, item, true);
      if (removal !== 'applied') {
        wishlistTransferError = {
          kind: item.wishlistKind, wishlistId: item.wishlistId,
          message: 'Added to the library, but the wish list changed during the transfer. Review it and the library before retrying.',
        };
        await Promise.all([loadAllMedia(), loadMedia(category, selectedConsole)]);
        return;
      }
      adminMessage = `${item.category === 'Music' ? 'Album' : 'Game'} added to the library.`;
      await Promise.all([loadAllMedia(), loadMedia(category, selectedConsole)]);
    } catch (error) {
      console.error('Wish list transfer failed:', error);
      wishlistTransferError = {
        kind: item.wishlistKind,
        wishlistId: item.wishlistId,
        message: completedWishlistTransfers.has(transferKey)
          ? 'Added to the library, but the wish list could not be updated. Check the library before retrying.'
          : 'Could not confirm the transfer. Check the library before retrying.',
      };
    } finally {
      adminBusy = false;
    }
  }

  async function addWishlistConsoleToLibrary(item: WishlistSystemItem) {
    const transferKey = `console:${item.wishlistId}`;
    if (adminBusy || bulkAddWishlistBusy || completedWishlistTransfers.has(transferKey)) return;
    if (!adminToken) {
      wishlistTransferError = { kind: 'console', wishlistId: item.wishlistId, message: 'Login required.' };
      return;
    }
    const storageIssue = wishlistStorageIssue('console');
    if (storageIssue) {
      wishlistTransferError = { kind: 'console', wishlistId: item.wishlistId, message: storageIssue };
      return;
    }

    adminBusy = true;
    wishlistTransferError = null;
    adminError = '';
    adminMessage = '';
    try {
      const response = await fetch(apiPath('/api/wishlist/transfers/console'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${adminToken}` },
        body: JSON.stringify({ wishlistId: item.wishlistId, item: wishlistConsoleLibraryPayload(item) }),
      });
      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        wishlistTransferError = { kind: 'console', wishlistId: item.wishlistId, message: 'Session expired. Log in again.' };
        return;
      }
      if (!response.ok) {
        wishlistTransferError = {
          kind: 'console',
          wishlistId: item.wishlistId,
          message: response.status === 409
            ? 'This entry may already be transferred or its system name or ID already exists. Check the library before retrying.'
            : response.status === 404
              ? 'The transfer endpoint is unavailable. Check the library and update the server before retrying.'
              : response.status >= 500
                ? 'Could not confirm the transfer. Check the library before retrying.'
                : 'Could not add console to the library.',
        };
        return;
      }
      await confirmWishlistConsoleTransfer(response);
      completedWishlistTransfers = new Set([...completedWishlistTransfers, transferKey]);
      const removal = await removeWishlistItemById('console', item.wishlistId, item, true);
      if (removal !== 'applied') {
        wishlistTransferError = {
          kind: 'console',
          wishlistId: item.wishlistId,
          message: 'Added to the library, but the wish list changed during the transfer. Review it and the library before retrying.',
        };
        await loadSystemsFromAPI();
        return;
      }
      adminMessage = 'Console added to the library.';
      await loadSystemsFromAPI();
    } catch (error) {
      console.error('Wish list console transfer failed:', error);
      wishlistTransferError = {
        kind: 'console',
        wishlistId: item.wishlistId,
        message: completedWishlistTransfers.has(transferKey)
          ? 'Added to the library, but the wish list could not be updated. Check the library before retrying.'
          : 'Could not confirm the transfer. Check the library before retrying.',
      };
    } finally {
      adminBusy = false;
    }
  }

  async function bulkAddWishlistToLibrary() {
    if (bulkAddWishlistBusy || adminBusy) return;
    if (!adminToken) {
      adminError = 'Login required.';
      return;
    }

    const section = wishlistAdminSection;
    const storageIssue = wishlistStorageIssue(section);
    if (storageIssue) {
      adminError = storageIssue;
      bulkAddWishlistStatusText = 'Transfer blocked until the wish list storage issue is resolved.';
      return;
    }
    const currentItems = section === 'console'
      ? consoleWishlist
      : section === 'games'
        ? gameWishlist
        : musicWishlist;
    const itemsToAdd = currentItems
      .filter((item) => !completedWishlistTransfers.has(`${section}:${item.wishlistId}`))
      .map((item) => ({ ...item }));
    const skippedCount = currentItems.length - itemsToAdd.length;
    bulkAddWishlistResults = [];
    bulkAddWishlistStatusText = '';
    adminError = '';
    adminMessage = '';

    if (!itemsToAdd.length) {
      if (skippedCount) {
        bulkAddWishlistStatusText = `${skippedCount} ${skippedCount === 1 ? 'item was' : 'items were'} already added in this tab; review the library before retrying.`;
      } else {
        adminMessage = `No ${section} wish list items to add.`;
      }
      return;
    }

    bulkAddWishlistBusy = true;

    let successCount = 0;
    let errorCount = 0;
    let unknownCount = 0;
    const addedWishlistIds = new Set<string>();
    const results: { title: string; status: 'success' | 'error'; message: string }[] = [];
    const expiredMessage = () => {
      const message = successCount > 0
        ? `Session expired after ${successCount} ${successCount === 1 ? 'item was' : 'items were'} added. They remain on the wish list; review them before retrying.`
        : 'Session expired. Log in again.';
      return message + (unknownCount ? ' Some transfer results could not be confirmed; check the library before retrying.' : '');
    };

    try {
      for (const item of itemsToAdd) {
        try {
          if (section === 'console') {
            const consoleItem = item as WishlistSystemItem;
            const response = await fetch(apiPath('/api/wishlist/transfers/console'), {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${adminToken}` },
              body: JSON.stringify({ wishlistId: consoleItem.wishlistId, item: wishlistConsoleLibraryPayload(consoleItem) }),
            });
            if (response.status === 401) {
              adminToken = '';
              localStorage.removeItem('ps2-admin-token');
              adminError = expiredMessage();
              return;
            }
            if (response.ok) {
              await confirmWishlistConsoleTransfer(response);
              successCount += 1;
              addedWishlistIds.add(consoleItem.wishlistId);
              completedWishlistTransfers = new Set([...completedWishlistTransfers, `${section}:${consoleItem.wishlistId}`]);
              results.push({ title: consoleItem.name, status: 'success', message: `Added console: ${consoleItem.name}` });
            } else if (response.status >= 500) {
              unknownCount += 1;
              results.push({ title: consoleItem.name, status: 'error', message: `Result unconfirmed (HTTP ${response.status}); check the library before retrying.` });
            } else if (response.status === 409) {
              errorCount += 1;
              results.push({ title: consoleItem.name, status: 'error', message: 'Already transferred or system name or ID exists; check the library before retrying.' });
            } else if (response.status === 404) {
              errorCount += 1;
              results.push({ title: consoleItem.name, status: 'error', message: 'Transfer endpoint unavailable; check the library and update the server before retrying.' });
            } else {
              errorCount += 1;
              results.push({ title: consoleItem.name, status: 'error', message: 'Failed to add console' });
            }
          } else {
            const mediaItem = item as WishlistMediaItem;
            const response = await fetch(apiPath('/api/wishlist/transfers/media'), {
              method: 'POST',
              headers: mediaHeaders(),
              body: JSON.stringify({ wishlistId: mediaItem.wishlistId, wishlistKind: mediaItem.wishlistKind, item: wishlistMediaLibraryPayload(mediaItem) }),
            });
            if (response.status === 401) {
              adminToken = '';
              localStorage.removeItem('ps2-admin-token');
              adminError = expiredMessage();
              return;
            }
            if (response.ok) {
              await confirmWishlistMediaTransfer(response);
              successCount += 1;
              addedWishlistIds.add(mediaItem.wishlistId);
              completedWishlistTransfers = new Set([...completedWishlistTransfers, `${section}:${mediaItem.wishlistId}`]);
              results.push({ title: mediaItem.title, status: 'success', message: `Added ${mediaItem.category === 'Music' ? 'album' : 'game'}: ${mediaItem.title}` });
            } else if (response.status >= 500) {
              unknownCount += 1;
              results.push({ title: mediaItem.title, status: 'error', message: `Result unconfirmed (HTTP ${response.status}); check the library before retrying.` });
            } else if (response.status === 409) {
              errorCount += 1;
              results.push({ title: mediaItem.title, status: 'error', message: 'Already transferred; check the library before removing or retrying.' });
            } else if (response.status === 404) {
              errorCount += 1;
              results.push({ title: mediaItem.title, status: 'error', message: 'Transfer endpoint unavailable; check the library and update the server before retrying.' });
            } else {
              errorCount += 1;
              results.push({ title: mediaItem.title, status: 'error', message: 'Failed to add item' });
            }
          }
        } catch (error) {
          console.error('Could not confirm wish list transfer:', error);
          unknownCount += 1;
          results.push({ title: 'name' in item ? item.name : item.title, status: 'error', message: 'Result unconfirmed; check the library before retrying.' });
        }
        bulkAddWishlistResults = [...results];
        bulkAddWishlistStatusText = `Processing ${results.length}/${itemsToAdd.length}...`;
      }

      let changedCount = 0;
      if (successCount > 0) {
        const transferred = new Map(itemsToAdd.filter((item) => addedWishlistIds.has(item.wishlistId))
          .map((item) => [item.wishlistId, item] as const));
        const removedIds = new Set<string>();
        const keepItem = (item: WishlistSystemItem | WishlistMediaItem) => {
          const original = transferred.get(item.wishlistId);
          if (!original) return true;
          if (wishlistTransferTargetChanged(section, original)) {
            changedCount += 1;
            return true;
          }
          removedIds.add(item.wishlistId);
          return false;
        };
        if (section === 'games') {
          gameWishlist = gameWishlist.filter(keepItem);
          if (removedIds.size) {
            const bases = new Map(
              (itemsToAdd as WishlistMediaItem[]).filter((item) => removedIds.has(item.wishlistId))
                .map((item) => [item.wishlistId, item] as const)
            );
            persistGameWishlist(bases);
          }
        } else {
          for (const original of transferred.values()) {
            let result;
            if (section === 'console' && original.wishlistKind === 'console') {
              result = await changeConsoleWishlist(original, null, true);
            } else if (section === 'music' && original.wishlistKind === 'music') {
              result = await changeMusicWishlist(original, null, true);
            } else {
              throw new Error('Wish-list transfer kind does not match the entry.');
            }
            if (result !== 'applied') changedCount += 1;
          }
        }
      }

      adminMessage = `Added ${successCount} ${successCount === 1 ? 'item' : 'items'} to the library.`;
      if (errorCount > 0) {
        adminError = `${errorCount} item${errorCount === 1 ? '' : 's'} failed to add.`;
      }
      bulkAddWishlistStatusText = `Complete: ${successCount} succeeded, ${errorCount} failed.`
        + (unknownCount ? ` ${unknownCount} transfer ${unknownCount === 1 ? 'result is' : 'results are'} unconfirmed; check the library before retrying.` : '')
        + (changedCount ? ` ${changedCount} ${changedCount === 1 ? 'item remains' : 'items remain'} on the wish list because of changes; review the library before retrying.` : '')
        + (skippedCount ? ` ${skippedCount} already added in this tab; review the library before retrying.` : '');
      await Promise.all([loadAllMedia(), loadMedia(category, selectedConsole)]);
    } catch (error) {
      console.error('Could not finish wish list transfer:', error);
      bulkAddWishlistStatusText = successCount > 0
        ? `${successCount} ${successCount === 1 ? 'item was' : 'items were'} added, but the wish list could not be updated. Check the library before retrying.`
        : 'Bulk transfer stopped. Check the library before retrying.';
      adminError = bulkAddWishlistStatusText;
    } finally {
      bulkAddWishlistBusy = false;
    }
  }

  async function deleteWishlistSelection(kind: WishlistKind, wishlistId: string, baseItem?: WishlistSystemItem | WishlistMediaItem) {
    try {
      const result = await removeWishlistItemById(kind, wishlistId, baseItem);
      if (result !== 'applied') {
        adminMessage = 'Deletion saved for conflict review.';
        return;
      }
    } catch (error) {
      console.error('Could not save wish list deletion:', error);
      adminError = unreadableWishlistStorage[kind]
        || (kind === 'games' ? gameWishlistStorageError : localWishlistStorageErrors[kind])
        || 'Could not save the wish list deletion.';
      return;
    }
    if (libraryView === 'wishlist' && stage === 'library') {
      void loadMedia(category, selectedConsole);
    }
    adminMessage = 'Wish list item deleted.';
  }

  function showBootSoundIndicator(isMuted: boolean) {
    bootSoundIndicator = isMuted ? '🔇 Muted' : '🔊 Sound On';
    bootSoundIndicatorVisible = true;

    if (bootSoundIndicatorTimeout) {
      clearTimeout(bootSoundIndicatorTimeout);
    }

    bootSoundIndicatorTimeout = setTimeout(() => {
      bootSoundIndicatorVisible = false;
    }, 900);
  }

  function setBootMuted(isMuted: boolean, showIndicator = false) {
    bootMuted = isMuted;
    if (bootVideoRef) {
      bootVideoRef.defaultMuted = isMuted;
      bootVideoRef.muted = isMuted;
      if (!isMuted) {
        bootVideoRef.volume = 1;
      }
    }

    if (showIndicator) {
      showBootSoundIndicator(isMuted);
    }
  }

  function toggleBootMute() {
    setBootMuted(!bootMuted, true);
  }

  function handleBootScreenTouchEnd(event: TouchEvent) {
    const target = event.target as HTMLElement | null;
    if (target?.closest('.boot-option')) return;
    if (!isMobile) return;

    const now = Date.now();
    if (now - bootLastTouchAt <= 330) {
      if (bootSkipTapTimeout) {
        clearTimeout(bootSkipTapTimeout);
        bootSkipTapTimeout = null;
      }
      toggleBootMute();
      bootLastTouchAt = 0;
      return;
    }
    bootLastTouchAt = now;
    if (bootSkipTapTimeout) {
      clearTimeout(bootSkipTapTimeout);
    }
    bootSkipTapTimeout = setTimeout(() => {
      bootSkipTapTimeout = null;
      bootLastTouchAt = 0;
      if (stage === 'boot' && !bootTextVisible) {
        skipBootIntro();
      }
    }, 340);
  }

  function handleBootScreenClick(event: MouseEvent) {
    const target = event.target as HTMLElement | null;
    if (target?.closest('.boot-option')) return;
    if (isMobile) return;
    // Desktop mute is controlled by the M key.
  }


  function emptyAdminForm(category: Category = 'Games'): AdminForm {
    return {
      id: null,
      title: '',
      category,
      platform: 'PlayStation 2',
      publishers: [],
      gameGenres: [],
      release_date: '',
      year_released: '',
      rating: 'RP',
      players: '',
      cooperative: 'No',
      artist: '',
      musicGenre: '',
      tags: '',
      cover_image: null,
      spine_image: null,
      disc_image: null,
      notes: '',
      starRating: null,
      ownedEdition: '',
      manualPrices: {},
      forgetListing: false,
      priceSettings: {},
    };
  }

  function normalizeSelectionValues(values: string[]) {
    return Array.from(new Set(values.map((value) => value.trim()).filter(Boolean)));
  }

  function splitDelimitedValues(value: string | null | undefined) {
    return normalizeSelectionValues((value ?? '').split(',').map((entry) => entry.trim()));
  }

  function combineSelectionValues(values: string[]) {
    const normalized = normalizeSelectionValues(values);
    return normalized.length > 0 ? normalized.join(', ') : null;
  }

  function buildOptionValues(defaultValues: string[], existingValues: string[]) {
    return normalizeSelectionValues([...defaultValues, ...existingValues]).sort((left, right) => left.localeCompare(right));
  }

  function normalizeConsoleKey(platform: string | null | undefined) {
    const value = (platform ?? '').toLowerCase();
    if (value === 'playstation 2') return 'ps2';
    if (value === 'playstation 3') return 'ps3';
    if (value === 'playstation 4') return 'ps4';
    if (value === 'nintendo ds') return 'nds';
    if (value === 'nintendo 3ds') return '3ds';
    if (value === 'gameboy') return 'gb';
    if (value === 'gamecube') return 'gamecube';
    if (value === 'wii') return 'wii';
    if (value === 'xbox') return 'xbox';
    if (value === 'xbox 360') return 'xbox360';
    return '';
  }

  function launchboxPlatformCandidates(platform: string | null | undefined) {
    const base = (platform ?? '').trim();
    if (!base) return [];

    const compact = base.toLowerCase().replace(/[^a-z0-9]+/g, '');
    const aliasMap: Record<string, string[]> = {
      ps1: ['PlayStation'],
      psx: ['PlayStation'],
      playstation1: ['PlayStation'],
      ps2: ['PlayStation 2'],
      playstation2: ['PlayStation 2'],
      ps3: ['PlayStation 3'],
      playstation3: ['PlayStation 3'],
      ps4: ['PlayStation 4'],
      playstation4: ['PlayStation 4'],
      nds: ['Nintendo DS'],
      nintendods: ['Nintendo DS'],
      ds: ['Nintendo DS'],
      '3ds': ['Nintendo 3DS'],
      nintendo3ds: ['Nintendo 3DS'],
      gc: ['GameCube'],
      gamecube: ['GameCube'],
      gb: ['GameBoy'],
      gameboy: ['GameBoy'],
      xbx: ['Xbox'],
      xbox360: ['Xbox 360'],
      x360: ['Xbox 360'],
    };

    const options = [base, ...(aliasMap[compact] ?? [])];
    return Array.from(new Set(options.map((value) => value.trim()).filter(Boolean)));
  }

  function inferAppearancePreset(platform: string | null | undefined) {
    const key = normalizeConsoleKey(platform);
    if (key === 'nds' || key === '3ds' || key === 'gb') return key;
    if (key === 'ps2' || key === 'ps3' || key === 'ps4' || key === 'gamecube' || key === 'wii' || key === 'xbox' || key === 'xbox360') return key;
    return 'generic-disc';
  }

  function getSystemAppearance(platform: string | null | undefined) {
    const system = availableConsoles.find((entry) => entry.name === (platform ?? ''));
    const preset = (system?.appearancePreset ?? inferAppearancePreset(platform) ?? 'generic-disc').toLowerCase();
    const inferredCartridge = preset === 'nds' || preset === '3ds' || preset === 'gb';
    const caseType = inferredCartridge ? 'cartridge' : (system?.caseType ?? 'disc');
    return { caseType, preset } as const;
  }

  function normalizeGameRating(rating: string | null | undefined): GameRating {
    const value = (rating ?? 'RP').toUpperCase().trim();
    const compact = value.replace(/\s+/g, ' ').trim();
    if (value === 'E') return 'E';
    if (value === 'E10' || value === 'E10+' || compact === 'EVERYONE 10+' || compact === 'EVERYONE10+') return 'E10+';
    if (compact === 'EVERYONE') return 'E';
    if (value === 'T') return 'T';
    if (compact === 'TEEN') return 'T';
    if (value === 'M') return 'M';
    if (compact === 'MATURE' || compact === 'MATURE 17+' || compact === 'MATURE17+') return 'M';
    if (value === 'AO') return 'AO';
    if (compact === 'ADULTS ONLY' || compact === 'ADULTS ONLY 18+' || compact === 'ADULTSONLY' || compact === 'ADULTSONLY18+') return 'AO';
    if (compact === 'RP' || compact === 'RATING PENDING' || compact === 'RATINGPENDING') return 'RP';
    return 'RP';
  }

  function normalizeGameTitle(title: string): string {
    const cleaned = title.trim().replace(/\s+/g, ' ');
    if (!cleaned) return '';
    const lowerWords = new Set(['a', 'an', 'and', 'as', 'at', 'but', 'by', 'for', 'from', 'in', 'into', 'nor', 'of', 'on', 'or', 'over', 'the', 'to', 'up', 'with']);
    const preserveWords = new Set(['II', 'III', 'IV', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV', 'XV', 'HD', '3D', 'DS', 'PSP', 'VR', 'USA', 'EU', 'USA.']);
    return cleaned
      .split(' ')
      .map((word: string, index: number, words: string[]) => {
        const stripped = word.replace(/^["'([{]+|["')\]}.,:;!?]+$/g, '');
        const punctuationPrefix = word.slice(0, word.indexOf(stripped));
        const punctuationSuffix = word.slice(word.indexOf(stripped) + stripped.length);
        const normalizedToken: string = stripped.includes('-')
          ? stripped.split('-').map((segment: string) => segment ? normalizeGameTitle(segment) : segment).join('-')
          : stripped;
        const upper: string = normalizedToken.toUpperCase();
        if (preserveWords.has(upper)) return `${punctuationPrefix}${upper}${punctuationSuffix}`;
        if (word.includes(':')) {
          return `${punctuationPrefix}${normalizedToken.split(':').map((segment: string, segmentIndex: number) => {
            if (segmentIndex === 0 || segmentIndex === words.length - 1) return segment ? normalizeGameTitle(segment) : segment;
            return segment;
          }).join(':')}${punctuationSuffix}`;
        }
        if (index !== 0 && lowerWords.has(normalizedToken.toLowerCase())) return `${punctuationPrefix}${normalizedToken.toLowerCase()}${punctuationSuffix}`;
        return `${punctuationPrefix}${normalizedToken ? normalizedToken[0].toUpperCase() + normalizedToken.slice(1).toLowerCase() : normalizedToken}${punctuationSuffix}`;
      })
      .join(' ')
      .replace(/\bVii\b/g, 'VII')
      .replace(/\bVi\b/g, 'VI')
      .replace(/\bViii\b/g, 'VIII')
      .replace(/\bIv\b/g, 'IV')
      .replace(/\bIii\b/g, 'III')
      .replace(/\bIi\b/g, 'II');
  }

  function isCartridgePlatform(platform: string | null | undefined) {
    return getSystemAppearance(platform).caseType === 'cartridge';
  }

  function caseGeometryClass(platform: string | null | undefined) {
    const { caseType, preset } = getSystemAppearance(platform);
    if (caseType === 'cartridge') {
      if (preset === 'nds') return ' disc-case--nds';
      if (preset === '3ds') return ' disc-case--3ds';
      if (preset === 'gb') return ' disc-case--gb';
      return ' disc-case--cart-generic';
    }
    if (preset === 'ps2') return ' disc-case--ps2';
    if (preset === 'ps3') return ' disc-case--ps3';
    if (preset === 'ps4') return ' disc-case--ps4';
    if (preset === 'gamecube') return ' disc-case--gamecube';
    if (preset === 'wii') return ' disc-case--wii';
    if (preset === 'xbox') return ' disc-case--xbox';
    if (preset === 'xbox360') return ' disc-case--xbox360';
    return '';
  }

  function discBackingClass(item: MediaItem) {
    const { caseType, preset } = getSystemAppearance(item.platform);
    if (caseType === 'cartridge') {
      if (preset === 'nds') return 'disc-shell--nds';
      if (preset === '3ds') return 'disc-shell--3ds';
      if (preset === 'gb') return 'disc-shell--gb';
      return 'disc-shell--cart-generic';
    }
    if (preset === 'ps2') return 'disc-shell--ps2';
    if (preset === 'ps3') return 'disc-shell--ps3';
    if (preset === 'ps4') return 'disc-shell--ps4';
    if (preset === 'gamecube') return 'disc-shell--gamecube';
    if (preset === 'wii') return 'disc-shell--wii';
    if (preset === 'xbox') return 'disc-shell--xbox';
    if (preset === 'xbox360') return 'disc-shell--xbox360';
    return 'disc-shell--default';
  }

  function sleep(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function navigationBlocked() {
    return isTransitioning && stage === transitionSourceStage;
  }

  function popupOverlayTransition(_node: Element): TransitionConfig {
    return {
      duration: reducedMotion ? 0 : 190,
      easing: cubicOut,
      css: (t) => `opacity: ${t};`,
    };
  }

  function popupPanelTransition(_node: Element): TransitionConfig {
    return {
      duration: reducedMotion ? 0 : 220,
      easing: cubicOut,
      css: (t) => {
        const scale = 0.97 + (0.03 * t);
        const y = (1 - t) * 10;
        return `opacity: ${t}; transform: translateY(${y}px) scale(${scale});`;
      },
    };
  }

  function stageTransition(_node: Element): TransitionConfig {
    return {
      duration: reducedMotion ? 0 : 280,
      easing: cubicOut,
      css: (t) => `opacity: ${t}; transform: translateY(${(1 - t) * 8}px);`,
    };
  }

  function menuTransition(_node: Element): TransitionConfig {
    return {
      duration: reducedMotion ? 0 : 180,
      easing: cubicOut,
      css: (t) => `opacity: ${t}; transform: translateY(${(1 - t) * -6}px);`,
    };
  }

  const modalFocusStack: HTMLElement[] = [];

  function modalFocus(node: HTMLElement) {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusable = () => [...node.querySelectorAll<HTMLElement>(
      'button, a[href], input, select, textarea, summary, [contenteditable="true"], [tabindex]',
    )].filter((element) => element.tabIndex >= 0
      && !element.matches(':disabled') && element.getClientRects().length > 0);
    const isTop = () => modalFocusStack[modalFocusStack.length - 1] === node;
    const focusInitial = () => {
      const initial = node.querySelector<HTMLElement>('#admin-password')
        ?? node.querySelector<HTMLElement>('.popup-close');
      (initial ?? focusable()[0] ?? node).focus();
    };

    modalFocusStack.push(node);
    const focusTimer = window.setTimeout(() => {
      if (node.isConnected && isTop() && !node.contains(document.activeElement)) focusInitial();
    }, 0);

    function handleTab(event: KeyboardEvent) {
      if (event.key !== 'Tab' || !isTop()) return;
      const controls = focusable();
      if (!controls.length) {
        event.preventDefault();
        node.focus();
        return;
      }
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (!node.contains(document.activeElement)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    const observer = new MutationObserver(() => {
      if (isTop() && node.isConnected && document.activeElement === document.body) focusInitial();
    });
    observer.observe(node, { childList: true, subtree: true });
    document.addEventListener('keydown', handleTab);
    return {
      destroy() {
        window.clearTimeout(focusTimer);
        observer.disconnect();
        document.removeEventListener('keydown', handleTab);
        const index = modalFocusStack.indexOf(node);
        if (index !== -1) modalFocusStack.splice(index, 1);
        if (previous?.isConnected && (node.contains(document.activeElement) || document.activeElement === document.body)) {
          previous.focus();
        }
      },
    };
  }

  function buildConsoleList(_mediaItems: MediaItem[], systems: EditableSystem[]) {
    // Sort by displayOrder (or alphabetically if displayOrder is missing)
    const sorted = [...systems].sort((a, b) => {
      const orderA = a.displayOrder ?? 999;
      const orderB = b.displayOrder ?? 999;
      if (orderA !== orderB) return orderA - orderB;
      return a.name.localeCompare(b.name);
    });

    return sorted.map((system) => ({
      name: system.name,
      shortName: system.shortName,
      logo: system.logo,
      logoImage: system.logoImage,
      caseType: system.caseType,
      appearancePreset: system.appearancePreset,
    }));
  }

  function findUnmatchedGamePlatforms(systems: EditableSystem[], owned: MediaItem[], wanted: WishlistMediaItem[]) {
    const names = new Set(systems.map((system) => system.name));
    const unmatched = new Map<string | null, { platform: string | null; owned: number; wanted: number }>();
    for (const [items, kind] of [[owned, 'owned'], [wanted, 'wanted']] as const) {
      for (const item of items) {
        if (item.category !== 'Games' || (item.platform !== null && names.has(item.platform))) continue;
        const platform = item.platform ?? null;
        const entry = unmatched.get(platform) ?? { platform, owned: 0, wanted: 0 };
        entry[kind] += 1;
        unmatched.set(platform, entry);
      }
    }
    return [...unmatched.values()].sort((a, b) => (a.platform ?? '').localeCompare(b.platform ?? ''));
  }

  function pagedItems() {
    const start = page * itemsPerPage;
    return media.slice(start, start + itemsPerPage);
  }

  let pageDirection = 0;
  let reducedMotion = false;

  function resetLibraryPage() {
    page = 0;
    pageDirection = 0;
  }

  function setPage(nextPage: number) {
    const next = Math.max(0, Math.min(activeStageTotalPages - 1, nextPage));
    if (next === page) return;
    pageDirection = Math.sign(next - page);
    page = next;
    history.pushState(currentHistoryState(), '');
  }

  function libraryPagination(node: HTMLElement) {
    let gesture: { id: number; x: number; y: number; dragging: boolean } | null = null;
    let suppressClickUntil = 0;
    const reset = () => {
      if (gesture && node.hasPointerCapture(gesture.id)) node.releasePointerCapture(gesture.id);
      gesture = null;
      node.classList.remove('dragging');
      node.style.removeProperty('--page-drag');
    };
    const down = (event: PointerEvent) => {
      if (!event.isPrimary || event.button !== 0 || libraryLoading || filteredTotalPages < 2) return;
      suppressClickUntil = 0;
      gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, dragging: false };
    };
    const move = (event: PointerEvent) => {
      if (!gesture || gesture.id !== event.pointerId) return;
      const dx = event.clientX - gesture.x;
      const dy = event.clientY - gesture.y;
      if (!gesture.dragging && Math.abs(dy) > 12 && Math.abs(dy) >= Math.abs(dx)) {
        reset();
        return;
      }
      if (!gesture.dragging && Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        gesture.dragging = true;
        node.setPointerCapture(event.pointerId);
        node.classList.add('dragging');
      }
      if (!gesture.dragging) return;
      event.preventDefault();
      suppressClickUntil = performance.now() + 500;
      node.style.setProperty('--page-drag', `${Math.max(-70, Math.min(70, dx * 0.3))}px`);
    };
    const up = (event: PointerEvent) => {
      if (!gesture || gesture.id !== event.pointerId) return;
      const dx = event.clientX - gesture.x;
      const dy = event.clientY - gesture.y;
      if (gesture.dragging) {
        suppressClickUntil = performance.now() + 500;
        if (Math.abs(dx) >= Math.max(48, node.clientWidth * 0.1) && Math.abs(dx) > Math.abs(dy) * 1.4) {
          setPage(page + (dx < 0 ? 1 : -1));
        }
      }
      reset();
    };
    const cancel = (event: PointerEvent) => {
      if (gesture?.id === event.pointerId) reset();
    };
    const click = (event: MouseEvent) => {
      if (event.detail > 0 && performance.now() < suppressClickUntil) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    };
    const drag = (event: DragEvent) => event.preventDefault();
    node.addEventListener('pointerdown', down);
    node.addEventListener('pointermove', move);
    node.addEventListener('pointerup', up);
    node.addEventListener('pointercancel', cancel);
    node.addEventListener('click', click, true);
    node.addEventListener('dragstart', drag);
    return { destroy() {
      reset();
      node.removeEventListener('pointerdown', down);
      node.removeEventListener('pointermove', move);
      node.removeEventListener('pointerup', up);
      node.removeEventListener('pointercancel', cancel);
      node.removeEventListener('click', click, true);
      node.removeEventListener('dragstart', drag);
    } };
  }

  function handleIconMove(event: MouseEvent) {
    const target = event.currentTarget as HTMLElement | null;
    if (!target) return;
    const rect = target.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const nx = x / Math.max(rect.width, 1) - 0.5;
    const rotateY = Math.max(-25, Math.min(25, nx * 50));

    target.style.setProperty('--cursor-x', `${x}px`);
    target.style.setProperty('--cursor-y', `${y}px`);
    target.style.setProperty('--ry', `${rotateY}deg`);
    target.classList.add('cursor-following');
  }

  function clearIconFollow(event: MouseEvent) {
    const target = event.currentTarget as HTMLElement | null;
    if (!target) return;
    target.classList.remove('cursor-following');
    target.style.removeProperty('--ry');
  }

  function supportsConsoleHover(event: PointerEvent) {
    if (event.pointerType) {
      return event.pointerType === 'mouse';
    }
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    }
    return true;
  }

  function clearConsoleHeaderSwapTimeout() {
    if (consoleHeaderSwapTimeout) {
      clearTimeout(consoleHeaderSwapTimeout);
      consoleHeaderSwapTimeout = null;
    }
  }

  function showConsoleHeaderHover(consoleName: string) {
    hoveredConsole = consoleName;
    clearConsoleHeaderSwapTimeout();

    if (consoleHeaderHoverVisible) return;

    consoleHeaderIdleVisible = false;
    consoleHeaderHoverVisible = false;
    consoleHeaderSwapTimeout = setTimeout(() => {
      consoleHeaderHoverVisible = true;
      consoleHeaderSwapTimeout = null;
    }, CONSOLE_HEADER_FADE_MS);
  }

  function showConsoleHeaderIdle() {
    clearConsoleHeaderSwapTimeout();

    if (!consoleHeaderHoverVisible) {
      hoveredConsole = null;
      consoleHeaderIdleVisible = true;
      return;
    }

    consoleHeaderHoverVisible = false;
    consoleHeaderIdleVisible = false;
    consoleHeaderSwapTimeout = setTimeout(() => {
      hoveredConsole = null;
      consoleHeaderIdleVisible = true;
      consoleHeaderSwapTimeout = null;
    }, CONSOLE_HEADER_FADE_MS);
  }

  function handleConsolePointerEnter(event: PointerEvent, consoleName: string) {
    if (!supportsConsoleHover(event)) return;
    showConsoleHeaderHover(consoleName);
  }

  function handleConsolePointerLeave(event: PointerEvent) {
    if (!supportsConsoleHover(event)) return;
    showConsoleHeaderIdle();
    clearIconFollow(event as unknown as MouseEvent);
  }

  function itemDelay(index: number) {
    if (reducedMotion) return 0;
    const column = index % 5;
    const row = Math.floor(index / 5);
    return row * 70 + column * 45;
  }

  function consoleDelay(index: number) {
    if (reducedMotion) return 0;
    const column = index % 5;
    const row = Math.floor(index / 5);
    return row * 80 + column * 50;
  }

  function iconInitials(title: string) {
    const pieces = title.split(' ').filter(Boolean).slice(0, 3);
    return pieces.map((piece) => piece[0]).join('').toUpperCase() || 'PS';
  }

  function releaseDate(item: MediaItem) {
    const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
    if (item.release_date) {
      const parts = item.release_date.split('-');
      if (parts.length === 3) {
        const [year, month, day] = parts;
        const monthName = MONTHS[parseInt(month, 10) - 1] ?? month;
        return `Release Date: ${monthName} ${parseInt(day, 10)}, ${year}`;
      }
    }
    if (item.year_released) return `Release Date: ${item.year_released}`;
    return 'Release Date: Unknown';
  }

  function releaseTagValue(item: MediaItem) {
    const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
    if (item.release_date) {
      const parts = item.release_date.split('-');
      if (parts.length === 3) {
        const [year, month, day] = parts;
        const monthName = MONTHS[parseInt(month, 10) - 1] ?? month;
        return `${monthName} ${parseInt(day, 10)}, ${year}`;
      }
    }
    if (item.year_released) return String(item.year_released);
    return 'Unknown';
  }

  function normalizeDateForInput(value: unknown): string {
    if (typeof value !== 'string') return '';
    const raw = value.trim();
    if (!raw) return '';

    if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;

    const slash = raw.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})$/);
    if (slash) {
      const [, y, m, d] = slash;
      return `${y}-${m.padStart(2, '0')}-${d.padStart(2, '0')}`;
    }

    const yearOnly = raw.match(/^(19|20)\d{2}$/);
    if (yearOnly) return `${raw}-01-01`;

    const parsed = new Date(raw);
    if (!Number.isNaN(parsed.getTime())) {
      const y = parsed.getFullYear();
      const m = String(parsed.getMonth() + 1).padStart(2, '0');
      const d = String(parsed.getDate()).padStart(2, '0');
      return `${y}-${m}-${d}`;
    }

    return '';
  }

  function detailText(item: MediaItem) {
    if (item.category === 'Music') {
      return `Genre: ${(item.genres || item.genre)?.trim() || 'Unknown'}`;
    }

    const genres = (item.genres ?? item.genre ?? '').trim() || 'Unknown genre';
    const publisher = (item.publisher ?? '').trim() || 'Unknown publisher';
    const players = item.players ? `${item.players} player${item.players === 1 ? '' : 's'}` : 'Players unknown';
    const cooperative = item.cooperative?.trim() ? `Co-op: ${item.cooperative}` : 'Co-op: Unknown';
    const rating = `Rated ${normalizeGameRating(item.rating)}`;

    return `${genres} | ${publisher} | ${players} | ${cooperative} | ${rating}`;
  }

  function parseDetailPriceData(item: MediaItem | null): DetailPriceData {
    if (!item) return { entries: [], owned: null, source: '', estimate: false, basis: 'asking' };
    const data = parsePriceData(item.price_data_json);
    const average = (data.average ?? {}) as Record<string, { url?: unknown } | undefined>;
    const ownedEdition = effectiveEdition(item, data);
    const editions = editionsFor(item.category);
    const base = editions.length ? editionValue(data, editions[0].id) : null;
    const entries = editions.map(({ id, label }, index): DetailPriceEntry => {
      const value = editionValue(data, id);
      const url = average[id]?.url;
      return {
        edition: id,
        label: label.toUpperCase(),
        value,
        url: typeof url === 'string' && url.startsWith('https://') ? url : null,
        manual: manualValue(data, id) !== null,
        owned: id === ownedEdition,
        premium: index > 0 && base !== null && base > 0 && value !== null ? ((value - base) / base) * 100 : null,
      };
    });
    const source = data.source === 'pricecharting' || data.source === 'discogs' || data.source === 'ebay'
      || data.source === 'manual' ? data.source : '';
    return {
      entries, owned: entries.find((entry) => entry.owned) ?? null, source, estimate: data.estimate === true,
      basis: data.price_basis === 'sold' ? 'sold' : 'asking',
    };
  }

  function priceSourceNote(entry: DetailPriceEntry, data: DetailPriceData): string {
    if (entry.manual) return 'Price you entered';
    if (entry.value === null) return 'No price yet';
    if (data.source === 'ebay') return data.basis === 'sold' ? 'eBay sold median' : 'eBay asking median';
    if (data.source === 'pricecharting') return 'PriceCharting guide value';
    if (data.source === 'discogs') return data.estimate ? 'Estimate from Discogs asking prices' : 'Discogs lowest asking price';
    return 'Saved price';
  }

  function formatPrice(value: number | null): string {
    if (value == null) return '—';
    return `$${value.toFixed(2)}`;
  }

  function formatPercentChange(value: number | null): string {
    if (value == null) return '—';
    const arrow = value >= 0 ? '↑' : '↓';
    return `${arrow} ${Math.abs(value).toFixed(2)}%`;
  }

  function openPriceSource(url: string | null) {
    if (!url) return;
    window.open(url, '_blank', 'noopener,noreferrer');
  }

  function formatFetchDate(value: string | null | undefined): string {
    if (!value) return '—';
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return '—';
    return parsed.toLocaleString([], {
      month: 'numeric',
      day: 'numeric',
      year: '2-digit',
      hour: 'numeric',
      minute: '2-digit',
      second: '2-digit',
      hour12: true,
    }).replace(',', ' -');
  }

  function formatCurrencyCompact(value: number): string {
    return `$${value.toFixed(2)}`;
  }

  function sumCollectionValue(items: MediaItem[]): number {
    return items.reduce((sum, item) => sum + collectionPrice(item), 0);
  }

  function isBlankTextValue(value: string | null | undefined): boolean {
    return !value || !value.trim();
  }

  function isEmptyGameArt(item: MediaItem): boolean {
    return isBlankTextValue(item.cover_image) || isBlankTextValue(item.disc_image) || isBlankTextValue(item.spine_image);
  }

  function isEmptyGameDetails(item: MediaItem): boolean {
    return isBlankTextValue(item.notes)
      || isBlankTextValue(item.publisher)
      || isBlankTextValue(item.genres ?? item.genre)
      || isBlankTextValue(item.release_date)
      || item.year_released == null
      || isBlankTextValue(item.rating)
      || item.players == null
      || isBlankTextValue(item.cooperative);
  }

  function isEmptyMusicArt(item: MediaItem): boolean {
    return isBlankTextValue(item.cover_image);
  }

  function isEmptyMusicDetails(item: MediaItem): boolean {
    return isBlankTextValue(item.genre) || isBlankTextValue(item.release_date) || item.year_released == null;
  }

  function isEmptyPriceData(item: MediaItem): boolean {
    return hasNoPrices(item.price_data_json);
  }

  function priceRunSummary(key: FetchToolKey, days: number, scope: string, library: MediaItem[], games: MediaItem[], music: MediaItem[]): string {
    const category = key === 'gamePrice' ? 'Games' : 'Music';
    const platform = category === 'Games' ? scope : 'all';
    const items = [
      ...library.filter((item) => item.category === category && (platform === 'all' || item.platform === platform)),
      ...(platform === 'all' ? category === 'Games' ? games : music : []),
    ];
    const empty = items.filter(isEmptyPriceData).length;
    const stale = items.filter((item) => isStalePrice(item.price_last_fetched_at, days || 30)).length;
    const limit = category === 'Games' ? ` Each run handles up to ${GAME_PRICE_RUN_LIMIT}.` : '';
    return `${empty} empty · ${stale} older than ${days || 30} days · ${items.length} total.${limit}`;
  }

  function providerSummary(key: FetchToolKey, status: PricingStatus | null): string {
    if (!status) return '';
    const paused = (seconds: number) => seconds > 0 ? ` (paused ${Math.ceil(seconds / 60)} min)` : '';
    const ebay = status.ebay.configured
      ? `eBay: ${status.ebay.calls_today} of ${status.ebay.daily_limit} calls used today${paused(status.ebay.blocked_seconds)}`
      : 'eBay: no API keys yet';
    const other = key === 'musicPrice'
      ? `Discogs: ${status.discogs.configured ? 'ready' : 'no token'}${paused(status.discogs.blocked_seconds)}`
      : status.ebay.configured ? '' : `PriceCharting: ${status.pricecharting.blocked_seconds > 0 ? '' : 'ready'}${paused(status.pricecharting.blocked_seconds)}`;
    return [ebay, other].filter(Boolean).join(' · ');
  }

  async function loadPricingStatus() {
    try {
      const response = await fetch(apiPath('/api/pricing/status'), { headers: mediaHeaders() });
      const payload = response.ok ? await response.json() : null;
      pricingStatus = payload?.ebay && payload.discogs && payload.pricecharting ? payload : null;
    } catch {
      pricingStatus = null;
    }
  }

  function resetFetchToolState(key: FetchToolKey) {
    fetchToolStates = {
      ...fetchToolStates,
      [key]: createFetchToolState(),
    };
  }

  function updateFetchToolState(key: FetchToolKey, patch: Partial<FetchToolState>) {
    if (!fetchToolsOpen) return;
    fetchToolStates = {
      ...fetchToolStates,
      [key]: {
        ...fetchToolStates[key],
        ...patch,
      },
    };
  }

  function upsertFetchToolActivity(
    key: FetchToolKey,
    entryKey: string,
    line: string,
    status: FetchToolActivityEntry['status'],
    message: string,
  ) {
    if (!fetchToolsOpen) return;
    const current = fetchToolStates[key].activity;
    const index = current.findIndex((entry) => entry.key === entryKey);
    const nextEntry: FetchToolActivityEntry = { key: entryKey, line, status, message };
    const next = index === -1
      ? [...current, nextEntry]
      : current.map((entry, i) => (i === index ? nextEntry : entry));
    updateFetchToolState(key, { activity: next });
  }

  function resetAllFetchToolStates() {
    fetchToolStates = {
      gameArt: createFetchToolState(),
      gameDetails: createFetchToolState(),
      gamePrice: createFetchToolState(),
      musicArt: createFetchToolState(),
      musicDetails: createFetchToolState(),
      musicPrice: createFetchToolState(),
    };
  }

  function closeFetchToolsPopup() {
    fetchToolsRunId += 1;
    fetchToolsCancelRequested = true;
    fetchToolsOpen = false;
    fetchToolsBusy = false;
    resetAllFetchToolStates();
  }

  function openFetchToolsPopup() {
    fetchToolsOpen = true;
    adminError = '';
    adminMessage = '';
    void loadPricingStatus();
  }

  async function readFetchToolResponse(response: Response) {
    try {
      return await response.json();
    } catch (error) {
      if (response.ok) throw error;
      return { detail: `Request failed (HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ''}).` };
    }
  }

  function applyGameFetchToWishlistItem(item: WishlistMediaItem, fetched: any, mode: 'art' | 'details' | 'all', force: boolean): WishlistMediaItem {
    const next = { ...item };
    if (mode === 'art' || mode === 'all') {
      const cover = typeof fetched?.coverImage === 'string' ? fetched.coverImage : '';
      const disc = typeof fetched?.discImage === 'string' ? fetched.discImage : '';
      const spine = typeof fetched?.spineImage === 'string' ? fetched.spineImage : '';
      if (cover && (force || isBlankTextValue(next.cover_image))) next.cover_image = cover;
      if (disc && (force || isBlankTextValue(next.disc_image))) next.disc_image = disc;
      if (spine && (force || isBlankTextValue(next.spine_image))) next.spine_image = spine;
    }
    if (mode === 'details' || mode === 'all') {
      const publishers = Array.isArray(fetched?.publishers)
        ? fetched.publishers.filter((entry: unknown) => typeof entry === 'string' && entry.trim())
        : [];
      const genres = Array.isArray(fetched?.gameGenres)
        ? fetched.gameGenres.filter((entry: unknown) => typeof entry === 'string' && entry.trim())
        : [];
      const notes = typeof fetched?.notes === 'string' ? fetched.notes : '';
      const cooperative = typeof fetched?.cooperative === 'string' ? fetched.cooperative : '';
      const rating = typeof fetched?.rating === 'string' ? fetched.rating : '';
      const releaseDate = typeof fetched?.release_date === 'string' ? fetched.release_date : '';
      const players = typeof fetched?.players === 'number' && Number.isFinite(fetched.players) ? fetched.players : null;
      const yearReleased = typeof fetched?.year_released === 'number' && Number.isFinite(fetched.year_released) ? fetched.year_released : null;

      if (notes && (force || isBlankTextValue(next.notes))) next.notes = notes;
      if (publishers.length && (force || isBlankTextValue(next.publisher))) next.publisher = publishers.join(', ');
      if (genres.length && (force || isBlankTextValue(next.genres ?? next.genre))) {
        next.genres = genres.join(', ');
        next.genre = genres[0];
      }
      if (releaseDate && (force || isBlankTextValue(next.release_date))) next.release_date = releaseDate;
      if (yearReleased != null && (force || next.year_released == null)) next.year_released = yearReleased;
      if (rating && (force || isBlankTextValue(next.rating))) next.rating = rating;
      if (cooperative && (force || isBlankTextValue(next.cooperative))) next.cooperative = cooperative;
      if (players != null && (force || next.players == null)) next.players = players;
    }
    return next;
  }

  function applyMusicFetchToWishlistItem(item: WishlistMediaItem, fetched: any, mode: 'art' | 'details' | 'all', force: boolean): WishlistMediaItem {
    const next = { ...item };
    if (mode === 'art' || mode === 'all') {
      const cover = typeof fetched?.coverImage === 'string' ? fetched.coverImage : '';
      if (cover && (force || isBlankTextValue(next.cover_image))) next.cover_image = cover;
    }
    if (mode === 'details' || mode === 'all') {
      const genre = typeof fetched?.genres === 'string' ? fetched.genres
        : typeof fetched?.genre === 'string' ? fetched.genre : '';
      const releaseDate = typeof fetched?.release_date === 'string' ? fetched.release_date : '';
      const yearReleased = typeof fetched?.year_released === 'number' && Number.isFinite(fetched.year_released) ? fetched.year_released : null;
      const notes = typeof fetched?.notes === 'string' ? fetched.notes : '';
      if (genre && (force || isBlankTextValue(next.genre))) {
        const genres = splitDelimitedValues(genre);
        next.genre = genres[0] ?? '';
        next.genres = combineSelectionValues(genres);
      }
      if (releaseDate && (force || isBlankTextValue(next.release_date))) next.release_date = releaseDate;
      if (yearReleased != null && (force || next.year_released == null)) next.year_released = yearReleased;
      if (notes && isBlankTextValue(next.notes)) next.notes = notes;
    }
    return next;
  }

  function applyPriceFetchToWishlistItem(item: WishlistMediaItem, fetched: any): WishlistMediaItem {
    const next = { ...item };
    const priceDataJson = typeof fetched?.price_data_json === 'string' ? fetched.price_data_json : '';
    const priceLastFetchedAt = typeof fetched?.price_last_fetched_at === 'string' ? fetched.price_last_fetched_at : '';
    if (priceDataJson) next.price_data_json = priceDataJson;
    if (priceLastFetchedAt) next.price_last_fetched_at = priceLastFetchedAt;
    return next;
  }

  function wishlistFetchTargetChanged(kind: 'games' | 'music', item: WishlistMediaItem): boolean {
    const items = kind === 'games' ? gameWishlist : musicWishlist;
    const storedItems = readWishlistStorage(kind);
    return JSON.stringify(items) !== JSON.stringify(storedItems)
      || JSON.stringify(items.find((entry) => entry.wishlistId === item.wishlistId)) !== JSON.stringify(item);
  }

  async function runFetchTool(key: FetchToolKey, includePopulated: boolean, staleDays = 0) {
    if (!isAdmin || fetchToolsBusy) return;
    const runId = ++fetchToolsRunId;

    type ToolSpec = {
      key: FetchToolKey;
      category: 'Games' | 'Music';
      mode: 'art' | 'details' | 'price';
      label: string;
      isEmpty: (item: MediaItem) => boolean;
      isEmptyWishlist: (item: WishlistMediaItem) => boolean;
    };

    const specs: Record<FetchToolKey, ToolSpec> = {
      gameArt: {
        key: 'gameArt',
        category: 'Games',
        mode: 'art',
        label: 'game art',
        isEmpty: isEmptyGameArt,
        isEmptyWishlist: isEmptyGameArt,
      },
      gameDetails: {
        key: 'gameDetails',
        category: 'Games',
        mode: 'details',
        label: 'game details',
        isEmpty: isEmptyGameDetails,
        isEmptyWishlist: isEmptyGameDetails,
      },
      gamePrice: {
        key: 'gamePrice',
        category: 'Games',
        mode: 'price',
        label: 'game prices',
        isEmpty: isEmptyPriceData,
        isEmptyWishlist: isEmptyPriceData,
      },
      musicArt: {
        key: 'musicArt',
        category: 'Music',
        mode: 'art',
        label: 'album art',
        isEmpty: isEmptyMusicArt,
        isEmptyWishlist: isEmptyMusicArt,
      },
      musicDetails: {
        key: 'musicDetails',
        category: 'Music',
        mode: 'details',
        label: 'album details',
        isEmpty: isEmptyMusicDetails,
        isEmptyWishlist: isEmptyMusicDetails,
      },
      musicPrice: {
        key: 'musicPrice',
        category: 'Music',
        mode: 'price',
        label: 'album prices',
        isEmpty: isEmptyPriceData,
        isEmptyWishlist: isEmptyPriceData,
      },
    };

    const spec = specs[key];
    if (!spec) return;
    const consoleScope = spec.category === 'Games' ? (fetchToolConsoleScopes[key] ?? 'all') : 'all';

    fetchToolsCancelRequested = false;
    fetchToolsBusy = true;
    resetFetchToolState(key);

    let libraryTargets = allMedia.filter((item) => item.category === spec.category)
      .filter((item) => spec.category !== 'Games' || consoleScope === 'all' || item.platform === consoleScope)
      .filter((item) => staleDays ? isStalePrice(item.price_last_fetched_at, staleDays) : includePopulated || spec.isEmpty(item));
    const wishlistPool = spec.category === 'Games' ? gameWishlist : musicWishlist;
    // Console scope only narrows game library runs; wishlists stay part of the all-libraries scope only.
    let wishlistTargets = (consoleScope === 'all' ? wishlistPool : [])
      .filter((item) => staleDays ? isStalePrice(item.price_last_fetched_at, staleDays) : includePopulated || spec.isEmptyWishlist(item));
    if (staleDays) {
      // Oldest first, so a limited run works through the backlog.
      const age = (item: MediaItem) => Date.parse(item.price_last_fetched_at ?? '') || 0;
      libraryTargets = [...libraryTargets].sort((a, b) => age(a) - age(b));
      wishlistTargets = [...wishlistTargets].sort((a, b) => age(a) - age(b));
    }
    let deferred = 0;
    if (key === 'gamePrice') {
      // Small runs keep PriceCharting traffic low; items not yet tried this session go first.
      const tried = (id: string) => gamePriceAttempts.has(id) ? 1 : 0;
      libraryTargets = [...libraryTargets].sort((a, b) => tried(`library-${a.id}`) - tried(`library-${b.id}`));
      wishlistTargets = [...wishlistTargets].sort((a, b) => tried(`wishlist-${a.wishlistId}`) - tried(`wishlist-${b.wishlistId}`));
      const matched = libraryTargets.length + wishlistTargets.length;
      libraryTargets = libraryTargets.slice(0, GAME_PRICE_RUN_LIMIT);
      wishlistTargets = wishlistTargets.slice(0, GAME_PRICE_RUN_LIMIT - libraryTargets.length);
      deferred = matched - libraryTargets.length - wishlistTargets.length;
    }
    let providerRefused = false;
    const total = libraryTargets.length + wishlistTargets.length;

    if (total === 0) {
      updateFetchToolState(key, {
        running: false,
        total: 0,
        processed: 0,
        progress: 100,
        showProgress: false,
        statusText: `No ${staleDays ? 'out-of-date ' : includePopulated ? '' : 'empty '}${spec.label} targets found.`,
        errorText: '',
      });
      fetchToolsBusy = false;
      return;
    }

    updateFetchToolState(key, {
      running: true,
      runningAction: staleDays ? 'stale' : includePopulated ? 'all' : 'empty',
      total,
      processed: 0,
      progress: 0,
      showProgress: true,
      statusText: `Preparing ${total} ${spec.label} item${total === 1 ? '' : 's'}...`,
      errorText: '',
      updatedCount: 0,
      activity: [],
    });

    let processed = 0;
    let updatedCount = 0;
    let errors = 0;

    for (const item of libraryTargets) {
      if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
      const activityKey = `library-${item.id}`;
      if (key === 'gamePrice') gamePriceAttempts.add(activityKey);
      upsertFetchToolActivity(key, activityKey, item.title, 'running', `Processing ${processed + 1}/${total}...`);
      let activityStatus: FetchToolActivityEntry['status'] = 'success';
      let activityMessage = `No updates needed (${processed + 1}/${total}).`;
      try {
        const response = await fetch(apiPath(
          spec.mode === 'price'
            ? `/api/pricing/fetch/${item.id}`
            : `${spec.category === 'Games' ? '/api/fetch-tools/game/' : '/api/fetch-tools/music/'}${item.id}`,
        ), {
          method: 'POST',
          headers: mediaHeaders(),
          body: spec.mode === 'price' ? undefined : JSON.stringify({ mode: spec.mode, force: includePopulated }),
        });
        if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
        if (response.status === 401) {
          adminToken = '';
          localStorage.removeItem('ps2-admin-token');
          updateFetchToolState(key, { errorText: 'Session expired. Log in again.' });
          break;
        }
        const payload = await readFetchToolResponse(response);
        if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
        providerRefused = spec.mode === 'price' && response.status === 503;
        if (!response.ok) {
          errors += 1;
          const message = payload?.detail || `Could not fetch ${spec.label} for ${item.title}.`;
          updateFetchToolState(key, { errorText: message });
          activityStatus = 'error';
          activityMessage = message;
        } else if (spec.mode === 'price') {
          updatedCount += 1;
          upsertMediaItem(payload as MediaItem);
          activityMessage = `Updated (${processed + 1}/${total}).`;
        } else if (payload?.changed) {
          updatedCount += 1;
          activityMessage = `Updated (${processed + 1}/${total}).`;
        }
        if (response.ok && typeof payload?.status_note === 'string' && payload.status_note.trim()) {
          activityMessage += ` ${payload.status_note.trim()}`;
        }
      } catch {
        if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
        errors += 1;
        const message = `Could not fetch ${spec.label} for ${item.title}.`;
        updateFetchToolState(key, { errorText: message });
        activityStatus = 'error';
        activityMessage = message;
      }
      upsertFetchToolActivity(key, activityKey, item.title, activityStatus, activityMessage);
      processed += 1;
      updateFetchToolState(key, {
        processed,
        progress: Math.round((processed / total) * 100),
        updatedCount,
        statusText: `Processing ${processed}/${total}... Updated ${updatedCount}.`,
      });
      if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen || providerRefused) break;
      await sleep(1100);
    }

    if (runId !== fetchToolsRunId) {
      void Promise.all([loadAllMedia(), loadMedia()]);
      return;
    }
    if (fetchToolsCancelRequested || !fetchToolsOpen || providerRefused || processed < libraryTargets.length) {
      updateFetchToolState(key, {
        running: false,
        runningAction: null,
        statusText: `Stopped at ${processed}/${total}.`,
      });
      fetchToolsBusy = false;
      await Promise.all([loadAllMedia(), loadMedia()]);
      return;
    }

    if (wishlistTargets.length && !providerRefused) {
      const wishlistKind = spec.category === 'Games' ? 'games' : 'music';
      for (const item of wishlistTargets) {
        if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
        const activityKey = `wishlist-${item.wishlistId}`;
        if (key === 'gamePrice') gamePriceAttempts.add(activityKey);
        upsertFetchToolActivity(key, activityKey, item.title, 'running', `Processing ${processed + 1}/${total}...`);
        let activityStatus: FetchToolActivityEntry['status'] = 'success';
        let activityMessage = `No updates needed (${processed + 1}/${total}).`;
        const priceRequest = JSON.stringify({
          title: item.title,
          category: item.category,
          platform: item.platform ?? selectedConsole ?? '',
          artist: item.artist ?? '',
          notes: item.notes,
          owned_edition: item.owned_edition ?? undefined,
          wishlist_id: item.wishlistId,
          price_data_json: item.price_data_json ?? undefined,
        });
        try {
          if (wishlistKind === 'games') {
            const response = await fetch(apiPath(spec.mode === 'price' ? '/api/pricing/fetch-wishlist' : '/api/launchbox/game-data'), {
              method: 'POST',
              headers: mediaHeaders(),
              body: spec.mode === 'price'
                ? priceRequest
                : JSON.stringify({ title: item.title, platform: item.platform ?? selectedConsole ?? '', item_id: null }),
            });
            if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
            if (response.status === 401) {
              adminToken = '';
              localStorage.removeItem('ps2-admin-token');
              updateFetchToolState(key, { errorText: 'Session expired. Log in again.' });
              break;
            }
            const payload = await readFetchToolResponse(response);
            if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
            providerRefused = spec.mode === 'price' && response.status === 503;
            if (response.ok && wishlistFetchTargetChanged(wishlistKind, item)) {
              errors += 1;
              activityStatus = 'error';
              activityMessage = 'Wish list changed while fetching; review changes in all tabs before retrying.';
              updateFetchToolState(key, { errorText: activityMessage });
            } else if (response.ok) {
              const nextItem = spec.mode === 'price'
                ? applyPriceFetchToWishlistItem(item, payload)
                : applyGameFetchToWishlistItem(item, payload, spec.mode, includePopulated);
              if (JSON.stringify(nextItem) !== JSON.stringify(item)) {
                updatedCount += 1;
                gameWishlist = gameWishlist.map((entry) => entry.wishlistId === item.wishlistId ? nextItem : entry);
                if (selectedWishlistItem?.wishlistId === item.wishlistId) selectedWishlistItem = nextItem;
                persistGameWishlist(new Map([[item.wishlistId, item]]));
                activityMessage = `Updated (${processed + 1}/${total}).`;
              }
              if (typeof payload?.status_note === 'string' && payload.status_note.trim()) {
                activityMessage += ` ${payload.status_note.trim()}`;
              }
            } else {
              errors += 1;
              const message = payload?.detail || `Could not fetch ${spec.label} for ${item.title} wish list entry.`;
              updateFetchToolState(key, { errorText: message });
              activityStatus = 'error';
              activityMessage = message;
            }
          } else {
            const response = await fetch(apiPath(spec.mode === 'price' ? '/api/pricing/fetch-wishlist' : '/api/fetch-tools/music-preview'), {
              method: 'POST',
              headers: mediaHeaders(),
              body: spec.mode === 'price' ? priceRequest : JSON.stringify({
                title: item.title, artist: item.artist ?? '', notes: item.notes,
                mode: spec.mode, force: includePopulated, genre: item.genre, cover_image: item.cover_image,
                release_date: item.release_date, year_released: item.year_released,
              }),
            });
            if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
            if (response.status === 401) {
              adminToken = '';
              localStorage.removeItem('ps2-admin-token');
              updateFetchToolState(key, { errorText: 'Session expired. Log in again.' });
              break;
            }
            const payload = await readFetchToolResponse(response);
            if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
            providerRefused = spec.mode === 'price' && response.status === 503;
            if (response.ok) {
              const nextItem = spec.mode === 'price'
                ? applyPriceFetchToWishlistItem(item, payload)
                : applyMusicFetchToWishlistItem(item, payload, spec.mode, includePopulated);
              if (JSON.stringify(nextItem) !== JSON.stringify(item)) {
                const result = await changeMusicWishlist(item, nextItem, false,
                  () => runId === fetchToolsRunId && !fetchToolsCancelRequested && fetchToolsOpen);
                if (result === 'cancelled') break;
                if (result === 'conflict') {
                  errors += 1;
                  activityStatus = 'error';
                  activityMessage = 'Wish list changed while fetching; the result was saved for conflict review.';
                  updateFetchToolState(key, { errorText: activityMessage });
                } else {
                  updatedCount += 1;
                  if (JSON.stringify(selectedWishlistItem) === JSON.stringify(item)) selectedWishlistItem = nextItem;
                  activityMessage = `Updated (${processed + 1}/${total}).`;
                }
              }
              if (activityStatus !== 'error' && typeof payload?.status_note === 'string' && payload.status_note.trim()) {
                activityMessage += ` ${payload.status_note.trim()}`;
              }
            } else {
              errors += 1;
              const message = payload?.detail || `Could not fetch ${spec.label} for ${item.title} wish list entry.`;
              updateFetchToolState(key, { errorText: message });
              activityStatus = 'error';
              activityMessage = message;
            }
          }
        } catch {
          if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen) break;
          errors += 1;
          const message = `Could not fetch ${spec.label} for ${item.title} wish list entry.`;
          updateFetchToolState(key, { errorText: message });
          activityStatus = 'error';
          activityMessage = message;
        }
        upsertFetchToolActivity(key, activityKey, item.title, activityStatus, activityMessage);
        processed += 1;
        updateFetchToolState(key, {
          processed,
          progress: Math.round((processed / total) * 100),
          updatedCount,
          statusText: `Processing ${processed}/${total}... Updated ${updatedCount}.`,
        });
        if (runId !== fetchToolsRunId || fetchToolsCancelRequested || !fetchToolsOpen || providerRefused) break;
        await sleep(1100);
      }
    }

    if (runId !== fetchToolsRunId) {
      void Promise.all([loadAllMedia(), loadMedia()]);
      return;
    }
    if (fetchToolsCancelRequested || !fetchToolsOpen || providerRefused || processed < total) {
      updateFetchToolState(key, {
        running: false,
        runningAction: null,
        statusText: `Stopped at ${processed}/${total}.`,
      });
      fetchToolsBusy = false;
      await Promise.all([loadAllMedia(), loadMedia()]);
      return;
    }

    updateFetchToolState(key, {
      running: false,
      runningAction: null,
      progress: 100,
      updatedCount,
      statusText: `Done. Updated ${updatedCount}/${total}.${deferred ? ` ${deferred} more left for a later run.` : ''}`,
      errorText: errors > 0
        ? `${errors} item${errors === 1 ? '' : 's'} failed. Latest error: ${fetchToolStates[key].errorText}`
        : fetchToolStates[key].errorText,
    });
    fetchToolsBusy = false;
    await Promise.all([loadAllMedia(), loadMedia()]);
  }

  function getRunningFetchToolKey() {
    return (Object.entries(fetchToolStates).find(([, state]) => state.running)?.[0] ?? null) as FetchToolKey | null;
  }

  function cancelFetchToolsOperation() {
    if (!fetchToolsBusy) return;
    fetchToolsCancelRequested = true;
    const runningKey = getRunningFetchToolKey();
    if (runningKey) {
      updateFetchToolState(runningKey, { statusText: 'Cancelling...' });
    }
  }

  function upsertMediaItem(updated: MediaItem) {
    allMedia = allMedia.map((entry) => entry.id === updated.id ? updated : entry);
    media = media.map((entry) => entry.id === updated.id ? updated : entry);
    if (selectedItem?.id === updated.id) {
      selectedItem = updated;
    }
  }

  function readPriceResult(payload: unknown, expectedId?: number) {
    if (!payload || typeof payload !== 'object') throw new Error('Invalid price response.');
    const result = payload as Record<string, unknown>;
    if ((expectedId !== undefined && result.id !== expectedId)
      || typeof result.price_data_json !== 'string'
      || typeof result.price_last_fetched_at !== 'string'
      || !result.price_last_fetched_at.trim()) {
      throw new Error('Invalid price response.');
    }
    const price = JSON.parse(result.price_data_json) as unknown;
    if (!price || typeof price !== 'object' || Array.isArray(price)) throw new Error('Invalid price response.');
    return {
      price_data_json: result.price_data_json,
      price_last_fetched_at: result.price_last_fetched_at,
    };
  }

  function applyOwnedPriceResult(id: number, price: ReturnType<typeof readPriceResult>) {
    allMedia = allMedia.map((entry) => entry.id === id ? { ...entry, ...price } : entry);
    media = media.map((entry) => entry.id === id ? { ...entry, ...price } : entry);
    const updated = allMedia.find((entry) => entry.id === id) ?? media.find((entry) => entry.id === id)
      ?? (selectedItem?.id === id ? { ...selectedItem, ...price } : undefined);
    if (updated) {
      collectionIndex = collectionIndex.map((entry) => entry.id === id
        ? { ...entry, priceValue: collectionPrice(updated) }
        : entry);
    }
    if (selectedItem?.id === id && !isWishlistMediaItem(selectedItem)) {
      selectedItem = { ...selectedItem, ...price };
    }
  }

  async function fetchDetailPriceData() {
    if (!detailItem || detailPriceFetchBusy) return;
    const wishlistTarget = detailIsWishlist ? selectedWishlistItem : null;
    const targetId = detailItem.id;

    detailPriceFetchError = '';
    detailPriceFetchStatus = 'Fetching latest pricing data...';
    detailPriceFetchProgress = 12;
    detailPriceFetchBusy = true;
    try {
      const endpoint = detailIsWishlist
        ? apiPath('/api/pricing/fetch-wishlist')
        : apiPath(`/api/pricing/fetch/${detailItem.id}`);
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: mediaHeaders(),
        body: detailIsWishlist && selectedWishlistItem
          ? JSON.stringify({
            title: selectedWishlistItem.title,
            category: selectedWishlistItem.category,
            platform: selectedWishlistItem.platform,
            artist: selectedWishlistItem.artist,
            notes: selectedWishlistItem.notes,
            owned_edition: selectedWishlistItem.owned_edition ?? undefined,
            wishlist_id: selectedWishlistItem.wishlistId,
            price_data_json: selectedWishlistItem.price_data_json ?? undefined,
          })
          : undefined,
      });
      detailPriceFetchProgress = 62;

      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        detailPriceFetchError = 'Session expired. Log in again.';
        detailPriceFetchStatus = 'Fetch failed.';
        detailPriceFetchProgress = 100;
        return;
      }

      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        detailPriceFetchError = payload?.detail || 'Could not fetch price data.';
        detailPriceFetchStatus = 'Fetch failed.';
        detailPriceFetchProgress = 100;
        return;
      }

      const price = readPriceResult(payload, wishlistTarget ? undefined : targetId);
      if (wishlistTarget) {
        if (selectedWishlistItem?.wishlistId !== wishlistTarget.wishlistId) throw new Error('Wish list selection changed.');
        const applied = await updateWishlistMediaItem(wishlistTarget, {
          ...wishlistTarget,
          ...price,
        });
        if (!applied) {
          detailPriceFetchStatus = 'Price change saved for conflict review.';
          detailPriceFetchProgress = 100;
          return;
        }
      } else {
        applyOwnedPriceResult(targetId, price);
      }
      detailPriceFetchStatus = 'Price data updated.';
      detailPriceFetchProgress = 100;
    } catch {
      detailPriceFetchError = 'Could not fetch price data.';
      detailPriceFetchStatus = 'Fetch failed.';
      detailPriceFetchProgress = 100;
    } finally {
      detailPriceFetchBusy = false;
    }
  }

  function closePriceAlternatives() {
    priceAlternativesOpen = false;
    priceAlternatives = [];
    priceAlternativesError = '';
    manualPriceSource = '';
  }

  async function applyManualPriceSource() {
    const value = manualPriceSource.trim();
    priceAlternativesError = '';
    if (priceAlternativesKind === 'game') {
      if (!/^https:\/\/www\.pricecharting\.com\/game\/(?:[a-z0-9%][a-z0-9%'&()!,.+:_-]*)\/(?:[a-z0-9%][a-z0-9%'&()!,.+:_-]*)\/?(?:\?.*)?$/i.test(value)) {
        priceAlternativesError = 'Enter an HTTPS www.pricecharting.com/game/… product URL.';
        return;
      }
      await applyPriceAlternative({ product_url: value });
    } else {
      const id = value.match(/^(?:https:\/\/www\.discogs\.com\/release\/)?([1-9]\d*)(?:-[^/?#]+)?\/?$/)?.[1];
      if (!id || !Number.isSafeInteger(Number(id))) {
        priceAlternativesError = 'Enter a positive Discogs release ID or https://www.discogs.com/release/… URL.';
        return;
      }
      await applyPriceAlternative({ release_id: Number(id) });
    }
  }

  async function openPriceAlternatives() {
    if (!detailItem || priceAlternativesBusy) return;
    if (detailItem.category !== 'Games' && detailItem.category !== 'Music') return;

    const title = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.title : detailItem.title;
    const platform = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.platform : detailItem.platform;
    const artist = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.artist : detailItem.artist;

    priceAlternativesKind = detailItem.category === 'Games' ? 'game' : 'music';
    priceAlternativesOpen = true;
    priceAlternativesBusy = true;
    priceAlternativesError = '';
    priceAlternatives = [];
    manualPriceSource = '';

    try {
      const endpoint = priceAlternativesKind === 'game' ? '/api/pricing/game-candidates' : '/api/pricing/music-candidates';
      const body = priceAlternativesKind === 'game'
        ? { title, platform }
        : { title, artist };
      const response = await fetch(apiPath(endpoint), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify(body),
      });

      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        priceAlternativesError = 'Session expired. Log in again.';
        return;
      }

      const data = await response.json().catch(() => null);
      if (!response.ok) {
        priceAlternativesError = data?.detail || 'Could not find pricing alternatives.';
        return;
      }

      priceAlternatives = Array.isArray(data?.results) ? data.results : [];
      if (!priceAlternatives.length) {
        priceAlternativesError = 'No alternatives were found.';
      }
    } catch {
      priceAlternativesError = 'Could not find pricing alternatives.';
    } finally {
      priceAlternativesBusy = false;
    }
  }

  async function applyPriceAlternative(candidate: Record<string, any>) {
    if (!detailItem || detailPriceFetchBusy) return;
    const wishlistTarget = detailIsWishlist ? selectedWishlistItem : null;
    const targetId = detailItem.id;

    detailPriceFetchError = '';
    detailPriceFetchStatus = 'Applying selected pricing source...';
    detailPriceFetchProgress = 12;
    detailPriceFetchBusy = true;
    try {
      const isGame = priceAlternativesKind === 'game';
      const endpoint = detailIsWishlist
        ? apiPath('/api/pricing/fetch-wishlist')
        : apiPath(`/api/pricing/fetch/${detailItem.id}`);

      const title = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.title : detailItem.title;
      const platform = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.platform : detailItem.platform;
      const artist = detailIsWishlist && selectedWishlistItem ? selectedWishlistItem.artist : detailItem.artist;

      const body = {
        title,
        category: detailItem.category,
        platform,
        artist,
        product_url: isGame ? candidate.product_url : undefined,
        release_id: !isGame ? candidate.release_id : undefined,
        notes: detailIsWishlist ? selectedWishlistItem?.notes : undefined,
        owned_edition: detailIsWishlist ? selectedWishlistItem?.owned_edition ?? undefined : undefined,
        wishlist_id: detailIsWishlist ? selectedWishlistItem?.wishlistId : undefined,
        price_data_json: detailIsWishlist ? selectedWishlistItem?.price_data_json ?? undefined : undefined,
      };

      const response = await fetch(endpoint, {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify(body),
      });
      detailPriceFetchProgress = 62;

      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        detailPriceFetchError = 'Session expired. Log in again.';
        detailPriceFetchStatus = 'Fetch failed.';
        detailPriceFetchProgress = 100;
        return;
      }

      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        detailPriceFetchError = payload?.detail || 'Could not apply the selected pricing source.';
        detailPriceFetchStatus = 'Fetch failed.';
        detailPriceFetchProgress = 100;
        return;
      }

      const price = readPriceResult(payload, wishlistTarget ? undefined : targetId);
      if (wishlistTarget) {
        if (selectedWishlistItem?.wishlistId !== wishlistTarget.wishlistId) throw new Error('Wish list selection changed.');
        const applied = await updateWishlistMediaItem(wishlistTarget, {
          ...wishlistTarget,
          ...price,
        });
        if (!applied) {
          detailPriceFetchStatus = 'Price change saved for conflict review.';
          detailPriceFetchProgress = 100;
          return;
        }
      } else {
        applyOwnedPriceResult(targetId, price);
      }
      detailPriceFetchStatus = 'Price data updated.';
      detailPriceFetchProgress = 100;
      closePriceAlternatives();
    } catch {
      detailPriceFetchError = 'Could not apply the selected pricing source.';
      detailPriceFetchStatus = 'Fetch failed.';
      detailPriceFetchProgress = 100;
    } finally {
      detailPriceFetchBusy = false;
    }
  }

  function renderStars(value: number | null, max = 5): string {
    if (value == null) return '';
    const filled = Math.max(0, Math.min(max, Math.round(value)));
    return '★'.repeat(filled) + '☆'.repeat(max - filled);
  }

  async function saveDetailRatingChanges() {
    if (!detailItem || !detailRatingDirty || detailRatingSaving) return;

    detailRatingSaving = true;
    detailRatingMessage = '';
    const nextRating = normalizeStarRating(detailEditedStarRating);

    try {
      if (detailIsWishlist && selectedWishlistItem) {
        const applied = await updateWishlistItemStarRating(selectedWishlistItem, nextRating);
        detailInitialStarRating = nextRating;
        detailRatingMessage = applied ? 'Saved.' : 'Saved for conflict review.';
        return;
      }

      if (!detailItem.id) {
        detailRatingMessage = 'Could not save changes.';
        return;
      }

      if (adminToken) {
        const payload: Omit<MediaItem, GameArtField> & Partial<Pick<MediaItem, GameArtField>> = {
          ...detailItem,
          star_rating: nextRating,
        };
        omitUnchangedArtwork(payload, detailItem, apiPath);
        const response = await fetch(apiPath(`/api/media/${detailItem.id}`), {
          method: 'PUT',
          headers: mediaHeaders(),
          body: JSON.stringify(payload),
        });
        if (!response.ok) {
          detailRatingMessage = 'Could not save changes.';
          return;
        }
        collectionIndex = collectionIndex.map((item) => item.id === detailItem?.id ? { ...item, star_rating: nextRating } : item);
        updateLibraryItemStarRating(detailItem.id, nextRating);
      } else {
        localStarRatingOverrides = { ...localStarRatingOverrides, [String(detailItem.id)]: nextRating };
        persistLocalStarRatingOverrides();
        updateLibraryItemStarRating(detailItem.id, nextRating);
      }

      detailInitialStarRating = nextRating;
      detailRatingMessage = 'Saved.';
    } catch {
      detailRatingMessage = 'Could not save changes.';
    } finally {
      detailRatingSaving = false;
    }
  }

  function addTag(tags: DetailTag[], seen: Set<string>, label: string, query: string, tone: DetailTagTone) {
    const normalizedLabel = label.trim();
    const normalizedQuery = query.trim();
    if (!normalizedLabel || !normalizedQuery) return;
    const key = `${normalizedLabel.toLowerCase()}|${normalizedQuery.toLowerCase()}`;
    if (seen.has(key)) return;
    seen.add(key);
    tags.push({ label: normalizedLabel, query: normalizedQuery, tone });
  }

  function detailTags(item: MediaItem): DetailTag[] {
    const tags: DetailTag[] = [];
    const seen = new Set<string>();

    if (item.category === 'Games') {
      addTag(tags, seen, `Platform: ${item.platform ?? selectedConsole ?? 'Unknown'}`, item.platform ?? selectedConsole ?? 'Unknown', 'blue');
      addTag(tags, seen, `Release: ${releaseTagValue(item)}`, item.year_released ? String(item.year_released) : releaseTagValue(item), 'cyan');

      for (const genre of splitDelimitedValues(item.genres ?? item.genre)) {
        addTag(tags, seen, `Genre: ${genre}`, genre, 'green');
      }

      for (const publisher of splitDelimitedValues(item.publisher)) {
        addTag(tags, seen, `Publisher: ${publisher}`, publisher, 'amber');
      }

      if (item.players != null) {
        const playerLabel = `${item.players} Player${item.players === 1 ? '' : 's'}`;
        addTag(tags, seen, `Players: ${playerLabel}`, `${item.players} players`, 'violet');
      }

      if (item.cooperative?.trim()) {
        addTag(tags, seen, `Co-op: ${item.cooperative}`, item.cooperative, 'rose');
      }

      addTag(tags, seen, `Rating: ${normalizeGameRating(item.rating)}`, normalizeGameRating(item.rating), 'blue');
      for (const tag of splitDelimitedValues(item.tags)) addTag(tags, seen, tag, tag, 'violet');
      return tags;
    }

    addTag(tags, seen, `Artist: ${item.artist?.trim() || 'Unknown'}`, item.artist?.trim() || 'Unknown', 'blue');
    const musicGenres = splitDelimitedValues(item.genres || item.genre);
    for (const genre of musicGenres.length ? musicGenres : ['Unknown']) {
      addTag(tags, seen, `Genre: ${genre}`, genre, 'green');
    }
    addTag(tags, seen, `Release: ${releaseTagValue(item)}`, item.year_released ? String(item.year_released) : releaseTagValue(item), 'cyan');

    if (item.format?.trim()) addTag(tags, seen, `Format: ${item.format}`, item.format, 'violet');
    if (item.region?.trim()) addTag(tags, seen, `Region: ${item.region}`, item.region, 'amber');
    for (const tag of splitDelimitedValues(item.tags)) addTag(tags, seen, tag, tag, 'violet');

    return tags;
  }

  function applyDetailTagFilter(query: string) {
    const normalizedQuery = query.trim();
    if (!normalizedQuery) return;
    librarySearch = normalizedQuery;
    librarySearchOpen = true;
    playersDropdownOpen = false;
    starDropdownOpen = false;
    resetLibraryPage();
    closeDetails();
  }

  function buildGameGenreOptions(mediaItems: MediaItem[]) {
    const existing = mediaItems
      .filter((item) => item.category === 'Games')
      .flatMap((item) => splitDelimitedValues(item.genres ?? item.genre));
    return buildOptionValues(gameGenreDefaults, existing);
  }

  function buildMusicGenreOptions(mediaItems: MediaItem[]) {
    const existing = mediaItems
      .filter((item) => item.category === 'Music')
      .map((item) => item.genres || item.genre)
      .filter(Boolean)
      .flatMap((value) => splitDelimitedValues(value));
    return buildOptionValues(musicGenreDefaults, existing);
  }

  function buildPublisherOptions(mediaItems: MediaItem[]) {
    const existing = mediaItems
      .filter((item) => item.category === 'Games')
      .flatMap((item) => splitDelimitedValues(item.publisher));
    return buildOptionValues(publisherDefaults, existing);
  }

  function updateAdminSelection(field: 'publishers' | 'gameGenres', value: string, action: 'add' | 'remove') {
    const normalizedValue = value.trim();
    if (!normalizedValue) return;
    const currentValues = adminForm[field];
    const nextValues = action === 'add'
      ? normalizeSelectionValues([...currentValues, normalizedValue])
      : currentValues.filter((entry) => entry !== normalizedValue);
    adminForm = { ...adminForm, [field]: nextValues };
  }

  function canFetchLaunchBoxGameData() {
    const title = (adminForm.title ?? '').trim();
    const platform = ((adminForm.platform ?? '').trim() || (selectedConsole ?? '').trim());
    return title.length > 0 && platform.length > 0;
  }

  function canFetchMusicAlbumData() {
    const title = (adminForm.title ?? '').trim();
    const artist = (adminForm.artist ?? '').trim();
    return title.length > 0 && artist.length > 0;
  }

  function launchboxArtKindForField(field: GameArtField): LaunchboxArtKind {
    if (field === 'cover_image') return 'cover';
    if (field === 'spine_image') return 'spine';
    return 'disc';
  }

  function adminArtLabel(field: GameArtField) {
    if (field === 'cover_image') return 'Box Art';
    if (field === 'spine_image') return 'Spine Art';
    return 'Disc/Cart Art';
  }

  function formatDataSourceLabel(value: unknown): string {
    const source = String(value ?? '').trim().toLowerCase();
    if (source === 'launchbox') return 'LaunchBox';
    if (source === 'mobygames') return 'MobyGames';
    if (source === 'rawg') return 'RAWG';
    if (source === 'igdb') return 'IGDB';
    if (source === 'libretro') return 'Libretro';
    if (source === 'wikidata') return 'Wikidata';
    if (source === 'cache') return 'cache';
    return 'backup source';
  }

  function unavailableArtLabel(resource: string, platform: string) {
    const normalized = resource.trim().toLowerCase();
    if (normalized === 'cover') return 'Box Art';
    if (normalized === 'spine') return 'Spine Art';
    if (normalized === 'cart') return 'Cart Art';
    if (normalized === 'disc') {
      const platformKey = platform.trim().toLowerCase();
      if (platformKey.includes('nintendo ds') || platformKey.includes('3ds') || platformKey.includes('game boy')) {
        return 'Cart Art';
      }
      return 'Disc Art';
    }
    return '';
  }

  function formatLaunchboxUnavailableStatus(resources: unknown, platform: string) {
    if (!Array.isArray(resources)) return '';
    const labels = resources
      .filter((entry): entry is string => typeof entry === 'string')
      .map((entry) => unavailableArtLabel(entry, platform))
      .filter((entry) => entry.trim().length > 0);
    if (!labels.length) return '';
    return `LaunchBox did not have ${labels.join(', ')} for this game. Missing fields were left unchanged.`;
  }

  function closeLaunchboxArtPicker() {
    launchboxArtPickerOpen = false;
    launchboxArtPickerBusy = false;
    launchboxArtPickerError = '';
    launchboxArtPickerStatus = '';
    launchboxArtOptions = [];
    launchboxArtOptionsBySource = { discogs: [], deezer: [] };
    launchboxArtPickerField = null;
    launchboxArtPickerSource = 'launchbox';
  }

  function clearAdminArtField(field: GameArtField) {
    adminForm = {
      ...adminForm,
      [field]: null,
    } as AdminForm;
    adminMessage = `${adminArtLabel(field)} cleared.`;
    adminError = '';
    launchboxFetchError = '';
  }

  function adminArtPickerSource(): ArtPickerSource {
    return adminForm.category === 'Music' ? 'music' : 'launchbox';
  }

  function adminArtPickerLabel(field: GameArtField) {
    if (adminForm.category === 'Music' && field === 'cover_image') return 'Album Art';
    return adminArtLabel(field);
  }

  async function openLaunchboxArtPicker(field: GameArtField) {
    if (launchboxArtPickerBusy) return;

    launchboxFetchError = '';
    adminError = '';
    adminMessage = '';

    const pickerSource = adminArtPickerSource();
    if (pickerSource === 'music') {
      if (!canFetchMusicAlbumData()) {
        launchboxFetchError = 'Enter an album title and artist first.';
        return;
      }
    } else if (!canFetchLaunchBoxGameData()) {
      launchboxFetchError = 'Enter a game title and select a platform first.';
      return;
    }

    launchboxArtPickerOpen = true;
    launchboxArtPickerBusy = true;
    launchboxArtPickerError = '';
    launchboxArtPickerStatus = '';
    launchboxArtPickerField = field;
    launchboxArtPickerSource = pickerSource;
    launchboxArtOptions = [];
    launchboxArtOptionsBySource = { discogs: [], deezer: [] };

    try {
      const isMusicPicker = launchboxArtPickerSource === 'music';
      const response = await fetch(apiPath(isMusicPicker ? '/api/discogs/music-art-options' : '/api/launchbox/game-art-options'), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify(isMusicPicker
          ? {
              title: (adminForm.title ?? '').trim(),
              artist: (adminForm.artist ?? '').trim(),
            }
          : {
              title: (adminForm.title ?? '').trim(),
              platform: ((adminForm.platform ?? '').trim() || (selectedConsole ?? '').trim()),
              art_type: launchboxArtKindForField(field),
            }),
      });
      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        adminError = 'Session expired. Log in again.';
        closeLaunchboxArtPicker();
        return;
      }

      const data = await response.json().catch(() => null);
      if (!response.ok) {
        launchboxArtPickerError = data?.detail ?? 'Could not find art options for this item from any source.';
        return;
      }

      const statusMessage = typeof data?.status_message === 'string' ? data.status_message.trim() : '';

      launchboxArtOptions = Array.isArray(data?.options)
        ? data.options.filter((entry: unknown) => typeof entry === 'string' && entry.trim())
        : [];

      if (isMusicPicker) {
        const sourceGroups = (data && typeof data === 'object' ? data.options_by_source : null) as
          | { discogs?: unknown; deezer?: unknown }
          | null;

        const discogsOptions = Array.isArray(sourceGroups?.discogs)
          ? sourceGroups.discogs.filter((entry: unknown) => typeof entry === 'string' && entry.trim()) as string[]
          : [];
        const deezerOptions = Array.isArray(sourceGroups?.deezer)
          ? sourceGroups.deezer.filter((entry: unknown) => typeof entry === 'string' && entry.trim()) as string[]
          : [];

        launchboxArtOptionsBySource = {
          discogs: discogsOptions,
          deezer: deezerOptions,
        };

        if (!launchboxArtOptions.length) {
          launchboxArtOptions = [...discogsOptions, ...deezerOptions];
        }
      }

      if (!launchboxArtOptions.length) {
        launchboxArtPickerError = statusMessage || 'No art options were returned for this item.';
      } else if (statusMessage) {
        launchboxArtPickerStatus = statusMessage;
      }
    } catch {
      launchboxArtPickerError = 'Could not fetch art options from any source.';
    } finally {
      launchboxArtPickerBusy = false;
    }
  }

  function chooseLaunchboxArtOption(imageData: string) {
    if (!launchboxArtPickerField || !imageData) return;
    const label = adminArtPickerLabel(launchboxArtPickerField);
    adminForm = {
      ...adminForm,
      [launchboxArtPickerField]: imageData,
    } as AdminForm;
    adminMessage = `${label} selected from available sources.`;
    adminError = '';
    launchboxFetchError = '';
    closeLaunchboxArtPicker();
  }

  function setLibraryAdminTab(tab: AdminLibraryTab) {
    libraryAdminTab = tab;
    adminListPage = 0;
    adminSearchCategory = tab === 'music' ? 'Music' : 'Games';
    adminSearchPlatform = tab === 'games' ? (selectedConsole ?? 'All') : 'All';
    if (adminEditingId === null) {
      resetAdminForm(tab === 'music' ? 'Music' : 'Games');
    }
  }

  function setWishlistAdminSection(section: WishlistAdminSection) {
    wishlistAdminSection = section;
    adminListPage = 0;
    adminSearchCategory = section === 'music' ? 'Music' : 'Games';
    adminSearchPlatform = section === 'games' ? (selectedConsole ?? 'All') : 'All';
    if (section === 'console') {
      resetWishlistSystemForm();
    } else if (wishlistEditingId === null) {
      resetAdminForm(section === 'music' ? 'Music' : 'Games');
    }
  }

  function activeBulkUploadSection(): BulkUploadSection {
    return libraryAdminTab === 'wishlists' ? wishlistAdminSection : libraryAdminTab;
  }

  function resetBulkUploadState(clearText = true) {
    bulkResults = [];
    if (clearText) bulkText = '';
    bulkTotalCount = 0;
    bulkProcessedCount = 0;
    bulkProgressPercent = 0;
    bulkStatusText = '';
    bulkErrorText = '';
    bulkResultsContext = '';
  }

  function bulkUploadHintText(section: BulkUploadSection) {
    if (section === 'console') {
      return 'One console per line. Optional: System Name | Short Name | Logo URL | disc|cartridge|hybrid';
    }
    if (section === 'games') {
      return 'One game title per line. Platform comes from the filter above.';
    }
    return 'One album per line: Album Title - Artist';
  }

  function bulkUploadPlaceholder(section: BulkUploadSection) {
    if (section === 'console') {
      return 'PlayStation 5\nNintendo Switch | NSW\nSega Saturn | SAT | https://example.com/logo.png | disc';
    }
    if (section === 'games') {
      return 'Final Fantasy VII\nShadow of the Colossus';
    }
    return 'Nevermind - Nirvana\nAbbey Road - The Beatles';
  }

  function bulkUploadActionLabel(section: BulkUploadSection) {
    if (section === 'console') return 'Upload Consoles';
    if (section === 'games') return 'Upload Games';
    return 'Upload Albums';
  }

  function normalizeBulkKey(...parts: Array<string | null | undefined>) {
    return parts.map((part) => (part ?? '').trim().toLowerCase()).join('::');
  }

  function buildWishlistConsoleFromBulkLine(line: string): { error: string } | { item: WishlistSystemItem } {
    const segments = line.split('|').map((segment) => segment.trim());
    const name = segments[0] ?? '';
    if (!name) {
      return { error: 'System name is required.' } as const;
    }

    const rawCaseType = (segments[3] ?? '').toLowerCase();
    const caseType = rawCaseType === 'disc' || rawCaseType === 'cartridge' || rawCaseType === 'hybrid'
      ? rawCaseType
      : undefined;

    const shortName = (segments[1] || name.slice(0, 3)).trim().toUpperCase();
    return {
      item: {
        id: name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || createWishlistId('console'),
        wishlistId: createWishlistId('console'),
        wishlistKind: 'console' as const,
        name,
        shortName,
        logo: shortName,
        logoImage: segments[2] || null,
        caseType,
        appearancePreset: null,
      },
    } as const;
  }

  function splitBulkMusicLine(line: string) {
    if (line.includes('|')) {
      const parts = line.split('|').map((part) => part.trim()).filter(Boolean);
      if (parts.length >= 2) {
        return { title: parts[0], artist: parts.slice(1).join(' | ') };
      }
    }

    const separatorIndex = line.lastIndexOf(' - ');
    if (separatorIndex <= 0) return null;

    const title = line.slice(0, separatorIndex).trim();
    const artist = line.slice(separatorIndex + 3).trim();
    if (!title || !artist) return null;
    return { title, artist };
  }

  function buildWishlistMediaFromBulkLine(kind: 'games' | 'music', line: string, platform: string): { error: string } | { item: WishlistMediaItem } {
    if (kind === 'games') {
      const title = normalizeGameTitle(line);
      if (!title) {
        return { error: 'Game title is required.' } as const;
      }

      return {
        item: {
          id: createWishlistMediaId(),
          wishlistId: createWishlistId('games'),
          wishlistKind: 'games' as const,
          title,
          category: 'Games',
          platform,
          genre: '',
          genres: null,
          year_released: null,
          release_date: null,
          rating: null,
          players: null,
          cooperative: null,
          artist: null,
          publisher: null,
          format: null,
          region: null,
          cover_image: null,
          spine_image: null,
          disc_image: null,
          tags: null,
          notes: null,
          star_rating: null,
        },
      } as const;
    }

    const parsed = splitBulkMusicLine(line);
    if (!parsed) {
      return { error: 'Use Album Title - Artist or Album Title | Artist.' } as const;
    }

    return {
      item: {
        id: createWishlistMediaId(),
        wishlistId: createWishlistId('music'),
        wishlistKind: 'music' as const,
        title: parsed.title,
        category: 'Music',
        platform: null,
        genre: '',
        genres: null,
        year_released: null,
        release_date: null,
        rating: null,
        players: null,
        cooperative: null,
        artist: parsed.artist,
        publisher: null,
        format: null,
        region: null,
        cover_image: null,
        spine_image: null,
        disc_image: null,
        tags: null,
        notes: null,
        star_rating: null,
      },
    } as const;
  }

  async function bulkUploadWishlist(lines: string[], bulkPlatform: string, section: WishlistAdminSection) {
    const nextResults: BulkResultEntry[] = [];
    let successCount = 0;
    let errorCount = 0;
    const seenKeys = new Set<string>();
    const existingKeys = new Set(
      (section === 'console'
        ? consoleWishlist.map((item) => normalizeBulkKey(item.name))
        : section === 'games'
          ? gameWishlist.map((item) => normalizeBulkKey(item.title, item.platform))
          : musicWishlist.map((item) => normalizeBulkKey(item.title, item.artist)))
    );

    for (const line of lines) {
      let uploadError = '';

      if (section === 'console') {
        const built = buildWishlistConsoleFromBulkLine(line);
        if ('error' in built) {
          uploadError = built.error;
        } else {
          const dedupeKey = normalizeBulkKey(built.item.name);
          if (existingKeys.has(dedupeKey) || seenKeys.has(dedupeKey)) {
            uploadError = 'Console is already on the wish list.';
          } else {
            const result = await changeConsoleWishlist(null, built.item);
            if (result === 'applied') {
              seenKeys.add(dedupeKey);
              successCount += 1;
              nextResults.push({ line, status: 'success', message: `Added: ${built.item.name}` });
            } else {
              uploadError = 'Entry changed; review the saved conflict.';
            }
          }
        }
      } else {
        const built = buildWishlistMediaFromBulkLine(section, line, bulkPlatform);
        if ('error' in built) {
          uploadError = built.error;
        } else {
          const dedupeKey = section === 'games'
            ? normalizeBulkKey(built.item.title, built.item.platform)
            : normalizeBulkKey(built.item.title, built.item.artist);
          if (existingKeys.has(dedupeKey) || seenKeys.has(dedupeKey)) {
            uploadError = section === 'games'
              ? 'Game is already on the wish list for this platform.'
              : 'Album is already on the wish list.';
          } else {
            if (section === 'games') {
              gameWishlist = [built.item, ...gameWishlist];
              persistGameWishlist();
            } else {
              const result = await changeMusicWishlist(null, built.item);
              if (result !== 'applied') uploadError = 'Entry changed; review the saved conflict.';
            }
            if (!uploadError) {
              seenKeys.add(dedupeKey);
              successCount += 1;
              nextResults.push({ line, status: 'success', message: `Added: ${built.item.title}` });
            }
          }
        }
      }

      if (uploadError) {
        errorCount += 1;
        nextResults.push({ line, status: 'error', message: `Error: ${uploadError}` });
      }

      bulkProcessedCount += 1;
      bulkProgressPercent = Math.round((bulkProcessedCount / bulkTotalCount) * 100);
      bulkResults = [...nextResults];
      const remaining = Math.max(0, bulkTotalCount - bulkProcessedCount);
      bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}. ${remaining} remaining. ${successCount} succeeded, ${errorCount} failed.`;
    }

    if (errorCount > 0) {
      bulkErrorText = `${errorCount} item${errorCount === 1 ? '' : 's'} failed. See details below.`;
    }
    adminMessage = successCount > 0
      ? `Added ${successCount} ${successCount === 1 ? 'item' : 'items'} to the wish list.`
      : '';

    if (libraryView === 'wishlist') {
      await loadMedia(category, selectedConsole);
    }
  }

  async function bulkUpload() {
    if (bulkBusy) return;
    bulkResults = [];
    bulkErrorText = '';
    bulkBusy = true;
    adminError = '';
    adminMessage = '';
    const lines = bulkText.split('\n').map((l) => l.trim()).filter(Boolean);
    const uploadTab = libraryAdminTab;
    const section = activeBulkUploadSection();
    bulkTotalCount = lines.length;
    bulkProcessedCount = 0;
    bulkProgressPercent = 0;
    bulkStatusText = lines.length ? `Starting upload for ${lines.length} item${lines.length === 1 ? '' : 's'}...` : '';
    if (!lines.length) { bulkBusy = false; return; }
    bulkResultsContext = `${section === 'console' ? 'Console' : section === 'games' ? 'Game' : 'Music'} ${uploadTab === 'wishlists' ? 'wish list' : 'library'}`;
    const fallbackBulkPlatform = (selectedConsole ?? activeConsole?.name ?? '').trim();
    const bulkPlatform = section === 'games'
      ? (adminSearchPlatform === 'All' ? fallbackBulkPlatform : adminSearchPlatform.trim())
      : '';
    if (section === 'games' && !bulkPlatform) {
      adminError = 'Select a platform filter above before bulk uploading games.';
      bulkErrorText = adminError;
      bulkStatusText = 'Upload blocked: select a platform first.';
      bulkBusy = false;
      return;
    }

    if (uploadTab === 'wishlists') {
      try {
        await bulkUploadWishlist(lines, bulkPlatform, section);
      } catch {
        adminError = 'Bulk upload failed.';
        bulkErrorText = adminError;
        bulkStatusText = 'Upload failed before completion.';
      } finally {
        bulkBusy = false;
        if (!bulkStatusText && bulkTotalCount > 0) {
          bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}.`;
        }
      }
      return;
    }

    const endpoint = uploadTab === 'games' ? '/api/bulk/games' : '/api/bulk/music';
    const nextResults: BulkResultEntry[] = [];
    let successCount = 0;
    let errorCount = 0;
    let needsReviewCount = 0;
    let unavailableResourceCount = 0;
    let unconfirmedCount = 0;
    const markUnconfirmed = (line: string) => {
      unconfirmedCount += 1;
      nextResults.push({
        line,
        status: 'error',
        unconfirmed: true,
        message: 'Result unconfirmed. Check the library before retrying; this item may already have been added.',
      });
    };

    try {
      for (const line of lines) {
        try {
          const response = await fetch(apiPath(endpoint), {
            method: 'POST',
            headers: mediaHeaders(),
            body: JSON.stringify(
              uploadTab === 'games'
                ? { items: [line], platform: bulkPlatform }
                : { items: [line] }
            ),
          });

          if (response.status === 401) {
            adminToken = '';
            localStorage.removeItem('ps2-admin-token');
            adminError = 'Session expired. Log in again.';
            bulkErrorText = adminError;
            nextResults.push({
              line,
              status: 'error',
              message: 'Error: Session expired. Log in again.',
            });
            errorCount += 1;
            bulkProcessedCount += 1;
            bulkProgressPercent = Math.round((bulkProcessedCount / bulkTotalCount) * 100);
            bulkResults = [...nextResults];
            bulkStatusText = `Stopped at ${bulkProcessedCount}/${bulkTotalCount}. ${successCount} succeeded, ${errorCount} failed.`;
            break;
          }

          const data = await response.json().catch(() => null);
          if (response.status >= 500) {
            markUnconfirmed(line);
          } else if (!response.ok) {
            const detail = typeof data?.detail === 'string' && data.detail.trim()
              ? data.detail
              : `Request failed (${response.status})`;
            nextResults.push({
              line,
              status: 'error',
              message: `Error: ${detail}`,
            });
            errorCount += 1;
          } else {
            const singleResult = Array.isArray(data?.results) && data.results.length === 1 ? data.results[0] : null;
            const validResult = singleResult?.line === line && (
              (singleResult.status === 'error' && typeof singleResult.error === 'string')
              || (['success', 'needs_review'].includes(singleResult.status)
                && Number.isSafeInteger(singleResult.id) && singleResult.id > 0)
            );
            if (!validResult) {
              markUnconfirmed(line);
            } else {
              const status: 'success' | 'error' | 'needs_review' = singleResult.status;
              const statusNote = typeof singleResult?.status_note === 'string' ? singleResult.status_note.trim() : '';
              const unavailableResources = Array.isArray(singleResult?.unavailable_resources)
                ? singleResult.unavailable_resources.filter((entry: unknown) => typeof entry === 'string' && entry.trim())
                : [];
              if (status === 'success') {
                successCount += 1;
                if (statusNote || unavailableResources.length) {
                  unavailableResourceCount += 1;
                }
              } else if (status === 'needs_review') {
                needsReviewCount += 1;
              } else {
                errorCount += 1;
              }
              nextResults.push({
                line: singleResult?.line ?? line,
                status,
                uploadKind: uploadTab,
                message: status === 'success'
                  ? (statusNote
                    ? `Added: ${singleResult?.title ?? 'Created item'} (${statusNote})`
                    : `Added: ${singleResult?.title ?? 'Created item'}`)
                  : status === 'needs_review'
                    ? `Needs review: ${singleResult?.title ?? 'Created item'} (${singleResult?.error ?? 'Ambiguous match'})`
                    : `Error: ${singleResult?.error ?? 'Unknown upload error'}`,
                id: typeof singleResult?.id === 'number' ? singleResult.id : undefined,
                platform: bulkPlatform || undefined,
                candidates: Array.isArray(singleResult?.candidates) ? singleResult.candidates : undefined,
              });
            }
          }
        } catch {
          markUnconfirmed(line);
        }

        bulkProcessedCount += 1;
        bulkProgressPercent = Math.round((bulkProcessedCount / bulkTotalCount) * 100);
        bulkResults = [...nextResults];
        const remaining = Math.max(0, bulkTotalCount - bulkProcessedCount);
        bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}. ${remaining} remaining. ${successCount} succeeded, ${errorCount} failed${needsReviewCount ? `, ${needsReviewCount} need review` : ''}${unconfirmedCount ? `, ${unconfirmedCount} unconfirmed` : ''}.`;
      }

      if (!bulkStatusText && bulkTotalCount > 0) {
        bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}. ${successCount} succeeded, ${errorCount} failed${needsReviewCount ? `, ${needsReviewCount} need review` : ''}.`;
      }
      if (unconfirmedCount > 0) {
        bulkErrorText = `${unconfirmedCount} result${unconfirmedCount === 1 ? ' is' : 's are'} unconfirmed. Check the library before retrying.`;
      } else if (unavailableResourceCount > 0) {
        bulkErrorText = `${unavailableResourceCount} successful item${unavailableResourceCount === 1 ? '' : 's'} had missing LaunchBox artwork resources. See details below.`;
      } else if (errorCount > 0) {
        bulkErrorText = `${errorCount} item${errorCount === 1 ? '' : 's'} failed. See details below.`;
      }
      await Promise.all([loadAllMedia(), loadMedia()]);
    } catch {
      adminError = 'Bulk upload failed.';
      bulkErrorText = adminError;
      bulkStatusText = 'Upload failed before completion.';
    } finally {
      bulkBusy = false;
      if (!bulkStatusText && bulkTotalCount > 0) {
        bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}.`;
      }
    }
  }

  function updateBulkResultEntry(id: number, patch: Partial<BulkResultEntry>) {
    bulkResults = bulkResults.map((entry) => (entry.id === id ? { ...entry, ...patch } : entry));
    const succeeded = bulkResults.filter((entry) => entry.status === 'success').length;
    const failed = bulkResults.filter((entry) => entry.status === 'error' && !entry.unconfirmed).length;
    const unconfirmed = bulkResults.filter((entry) => entry.unconfirmed).length;
    const review = bulkResults.filter((entry) => entry.status === 'needs_review').length;
    const remaining = Math.max(0, bulkTotalCount - bulkProcessedCount);
    bulkStatusText = `Processed ${bulkProcessedCount}/${bulkTotalCount}. ${remaining} remaining. ${succeeded} succeeded, ${failed} failed${review ? `, ${review} need review` : ''}${unconfirmed ? `, ${unconfirmed} unconfirmed` : ''}.`;
  }

  async function resolveBulkReviewItem(result: BulkResultEntry, candidate: Record<string, any>) {
    if (!result.id || !result.uploadKind || result.resolving) return;
    const id = result.id;
    updateBulkResultEntry(id, { resolving: true });

    try {
      const isGame = result.uploadKind === 'games';
      const response = isGame
        ? await fetch(apiPath('/api/launchbox/game-data'), {
            method: 'POST',
            headers: mediaHeaders(),
            body: JSON.stringify({
              title: candidate.title,
              platform: candidate.platform || result.platform,
              item_id: result.id,
              launchbox_url: candidate.launchbox_url,
            }),
          })
        : await fetch(apiPath(`/api/fetch-tools/music/${result.id}`), {
            method: 'POST',
            headers: mediaHeaders(),
            body: JSON.stringify({ mode: 'all', force: true, album_id: candidate.album_id }),
          });

      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        adminError = 'Session expired. Log in again.';
        updateBulkResultEntry(id, { resolving: false });
        return;
      }

      const data = await response.json().catch(() => null);
      if (!response.ok) {
        updateBulkResultEntry(id, {
          resolving: false,
          message: `Needs review: ${data?.detail || 'Could not apply the selected match.'}`,
        });
        return;
      }

      updateBulkResultEntry(id, {
        resolving: false,
        resolved: true,
        status: 'success',
        message: `Added: ${candidate.title}`,
      });
      await Promise.all([loadAllMedia(), loadMedia()]);
    } catch {
      updateBulkResultEntry(id, { resolving: false, message: 'Needs review: Network failure while resolving.' });
    }
  }

  async function fetchLaunchBoxGameData(launchboxUrlOverride?: string | Event) {
    launchboxFetchError = '';
    adminError = '';
    adminMessage = '';
    const manualLaunchboxUrl = typeof launchboxUrlOverride === 'string'
      ? launchboxUrlOverride.trim()
      : '';
    if (!manualLaunchboxUrl && !canFetchLaunchBoxGameData()) {
      launchboxFetchError = 'Enter a game title and select a platform first.';
      return;
    }

    if (manualLaunchboxUrl && !manualLaunchboxUrl.includes('launchbox-app.com')) {
      launchboxFetchError = 'Enter a valid LaunchBox game details URL.';
      return;
    }

    const lookupRevision = adminLookupRevision;
    const lookupDraft = JSON.stringify(adminForm);
    launchboxFetchBusy = true;
    try {
      const title = (adminForm.title ?? '').trim();
      const requestedPlatform = ((adminForm.platform ?? '').trim() || (selectedConsole ?? '').trim());
      if (!requestedPlatform) {
        launchboxFetchError = 'Select a platform first.';
        return;
      }

      const platformCandidates = manualLaunchboxUrl ? [requestedPlatform] : launchboxPlatformCandidates(requestedPlatform);
      const endpointCandidates = ['/api/launchbox/game-data'];

      let response: Response | null = null;
      let data: any = null;
      let lastErrorDetail = '';

      outer: for (const endpoint of endpointCandidates) {
        for (const platform of platformCandidates) {
          const nextResponse = await fetch(apiPath(endpoint), {
            method: 'POST',
            headers: mediaHeaders(),
            body: JSON.stringify({
              title,
              platform,
              item_id: adminForm.id ?? null,
              launchbox_url: manualLaunchboxUrl || null,
            }),
          });

          if (nextResponse.status === 401) {
            adminToken = '';
            localStorage.removeItem('ps2-admin-token');
            adminError = 'Session expired. Log in again.';
            return;
          }

          const nextData = await nextResponse.json().catch(() => null);
          if (lookupRevision !== adminLookupRevision || JSON.stringify(adminForm) !== lookupDraft) {
            launchboxFetchError = 'The form changed during lookup; fetched data was not applied.';
            return;
          }
          response = nextResponse;
          data = nextData;

          if (nextResponse.ok) {
            break outer;
          }

          lastErrorDetail = typeof nextData?.detail === 'string' ? nextData.detail : '';

          // Continue trying aliases/endpoints only for match/path issues.
          if (![404, 405, 502].includes(nextResponse.status)) {
            break outer;
          }
        }
      }

      if (!response) {
        launchboxFetchError = 'Could not fetch game data from available sources.';
        return;
      }

      if (!response.ok) {
        launchboxFetchError = lastErrorDetail || data?.detail || `LaunchBox request failed (${response.status}).`;
        if (response.status === 409 && title) {
          await searchLaunchboxTitleSuggestions(title);
        }
        return;
      }

      const sourceLabel = formatDataSourceLabel(data?.data_source);
      const unavailableStatus = formatLaunchboxUnavailableStatus(
        data?.launchbox_unavailable_resources,
        requestedPlatform,
      );

      adminForm = {
        ...adminForm,
        title: /\[[^\]]+\]\s*$/.test(adminForm.title) ? adminForm.title : data?.title ?? adminForm.title,
        // Keep the selected platform from the form to avoid dropdown mismatches
        // when LaunchBox returns labels that do not exist in local console options.
        platform: adminForm.platform,
        publishers: Array.isArray(data?.publishers) ? normalizeSelectionValues(data.publishers) : adminForm.publishers,
        gameGenres: Array.isArray(data?.gameGenres) ? normalizeSelectionValues(data.gameGenres) : adminForm.gameGenres,
        release_date: normalizeDateForInput(data?.release_date) || adminForm.release_date,
        year_released: data?.year_released ? String(data.year_released) : adminForm.year_released,
        rating: normalizeGameRating(data?.rating ?? adminForm.rating),
        players: data?.players ? String(data.players) : adminForm.players,
        cooperative: data?.cooperative ?? adminForm.cooperative,
        notes: data?.notes ?? adminForm.notes,
        cover_image: data?.coverImage ?? adminForm.cover_image,
        spine_image: data?.spineImage ?? adminForm.spine_image,
        disc_image: data?.discImage ?? adminForm.disc_image,
      };

      if (data?.publishers?.length) {
        adminPublisherChoice = '';
      }
      if (data?.gameGenres?.length) {
        adminGameGenreChoice = '';
      }
      adminMessage = `Game data loaded from ${sourceLabel}.`;
      launchboxFetchError = unavailableStatus;
    } catch {
      launchboxFetchError = 'Could not fetch game data from available sources.';
    } finally {
      launchboxFetchBusy = false;
    }
  }

  function closeLaunchboxTitleSuggestions() {
    launchboxTitleSuggestionsOpen = false;
    launchboxTitleSuggestions = [];
  }

  async function searchLaunchboxTitleSuggestions(query: string, requestId = ++launchboxTitleSuggestionsRequestId) {
    launchboxTitleSuggestionsBusy = true;
    try {
      const platform = ((adminForm.platform ?? '').trim() || (selectedConsole ?? '').trim());
      const response = await fetch(apiPath('/api/launchbox/search'), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify({ title: query, platform: platform || null }),
      });
      if (requestId !== launchboxTitleSuggestionsRequestId) return;
      const data = await response.json();
      if (requestId !== launchboxTitleSuggestionsRequestId) return;
      if (!response.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : `Game search failed (${response.status}).`);
      }
      launchboxTitleSuggestions = Array.isArray(data?.results) ? data.results : [];
      launchboxTitleSuggestionsOpen = launchboxTitleSuggestions.length > 0;
      if (!launchboxTitleSuggestions.length) titleSuggestionsError = 'No games found. Refine the title or enter details manually.';
    } catch (error) {
      if (requestId === launchboxTitleSuggestionsRequestId) {
        launchboxTitleSuggestions = [];
        titleSuggestionsError = error instanceof Error ? error.message : 'Game search failed.';
      }
    } finally {
      if (requestId === launchboxTitleSuggestionsRequestId) {
        launchboxTitleSuggestionsBusy = false;
      }
    }
  }

  const LAUNCHBOX_TITLE_MIN_QUERY_LENGTH = 2;
  const LAUNCHBOX_TITLE_DEBOUNCE_MS = 350;
  const LAUNCHBOX_TITLE_BLUR_CLOSE_DELAY_MS = 150;

  function handleAdminTitleInput() {
    adminLookupRevision += 1;
    const gameRequestId = ++launchboxTitleSuggestionsRequestId;
    const musicRequestId = ++musicAlbumSuggestionsRequestId;
    closeLaunchboxTitleSuggestions();
    closeMusicAlbumSuggestions();
    launchboxTitleSuggestionsBusy = false;
    musicAlbumSuggestionsBusy = false;
    titleSuggestionsError = '';
    titleSuggestionIndex = -1;
    if (launchboxTitleSuggestionsTimer) {
      clearTimeout(launchboxTitleSuggestionsTimer);
      launchboxTitleSuggestionsTimer = null;
    }
    if (musicAlbumSuggestionsTimer) {
      clearTimeout(musicAlbumSuggestionsTimer);
      musicAlbumSuggestionsTimer = null;
    }
    const query = (adminForm.title ?? '').trim();
    const section = activeBulkUploadSection();

    if (section !== 'games') {
      launchboxTitleSuggestionsRequestId += 1;
      closeLaunchboxTitleSuggestions();
      launchboxTitleSuggestionsBusy = false;
    }
    if (section !== 'music') {
      musicAlbumSuggestionsRequestId += 1;
      closeMusicAlbumSuggestions();
      musicAlbumSuggestionsBusy = false;
    }

    if (query.length < LAUNCHBOX_TITLE_MIN_QUERY_LENGTH) {
      return;
    }

    if (section === 'games') {
      launchboxTitleSuggestionsBusy = true;
      launchboxTitleSuggestionsTimer = setTimeout(() => {
        searchLaunchboxTitleSuggestions(query, gameRequestId);
      }, LAUNCHBOX_TITLE_DEBOUNCE_MS);
    } else if (section === 'music') {
      musicAlbumSuggestionsBusy = true;
      musicAlbumSuggestionsTimer = setTimeout(() => {
        searchMusicAlbumSuggestions(query, musicRequestId);
      }, LAUNCHBOX_TITLE_DEBOUNCE_MS);
    }
  }

  function handleAdminTitleFocus() {
    const query = (adminForm.title ?? '').trim();
    if (query.length < LAUNCHBOX_TITLE_MIN_QUERY_LENGTH) return;
    if (launchboxTitleSuggestions.length > 0) {
      launchboxTitleSuggestionsOpen = true;
    }
    if (musicAlbumSuggestions.length > 0) {
      musicAlbumSuggestionsOpen = true;
    }
  }

  function handleAdminTitleBlur() {
    // Delay closing so a click on a suggestion registers before the dropdown unmounts.
    setTimeout(() => {
      if (document.activeElement?.closest('.admin-title-autocomplete')) return;
      launchboxTitleSuggestionsOpen = false;
      musicAlbumSuggestionsOpen = false;
    }, LAUNCHBOX_TITLE_BLUR_CLOSE_DELAY_MS);
  }

  function handleTitleSearchKeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      launchboxTitleSuggestionsRequestId += 1;
      musicAlbumSuggestionsRequestId += 1;
      if (launchboxTitleSuggestionsTimer) clearTimeout(launchboxTitleSuggestionsTimer);
      if (musicAlbumSuggestionsTimer) clearTimeout(musicAlbumSuggestionsTimer);
      closeLaunchboxTitleSuggestions();
      closeMusicAlbumSuggestions();
      launchboxTitleSuggestionsBusy = musicAlbumSuggestionsBusy = false;
      return;
    }
    const count = launchboxTitleSuggestionsOpen ? launchboxTitleSuggestions.length
      : musicAlbumSuggestionsOpen ? musicAlbumSuggestions.length : 0;
    if (!count) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      titleSuggestionIndex = (titleSuggestionIndex + (event.key === 'ArrowDown' ? 1 : count - 1) + count) % count;
    } else if (event.key === 'Enter' && titleSuggestionIndex >= 0) {
      event.preventDefault();
      if (launchboxTitleSuggestionsOpen) void selectLaunchboxTitleSuggestion(launchboxTitleSuggestions[titleSuggestionIndex]);
      else void selectMusicAlbumSuggestion(musicAlbumSuggestions[titleSuggestionIndex]);
    }
  }

  async function selectLaunchboxTitleSuggestion(suggestion: { title: string; platform: string; launchbox_url: string }) {
    launchboxTitleSuggestionsRequestId += 1;
    launchboxTitleSuggestionsBusy = false;
    titleSuggestionsError = '';
    const matchingSystem = editableSystems.find((system) =>
      launchboxPlatformCandidates(system.name).some((platform) => normalizeConsoleKey(platform) === normalizeConsoleKey(suggestion.platform))
    );
    const copyLabel = adminForm.title.match(/\[[^\]]+\]\s*$/)?.[0];
    adminForm = { ...adminForm, title: suggestion.title + (copyLabel ? ` ${copyLabel}` : ''), platform: matchingSystem?.name ?? adminForm.platform };
    closeLaunchboxTitleSuggestions();
    await fetchLaunchBoxGameData(suggestion.launchbox_url);
  }

  async function fetchLaunchBoxGameDataFromUrl() {
    const manualLaunchboxUrl = (launchboxManualUrl ?? '').trim();
    if (!manualLaunchboxUrl) {
      launchboxFetchError = 'Enter a LaunchBox game details URL first.';
      return;
    }
    await fetchLaunchBoxGameData(manualLaunchboxUrl);
  }

  async function fetchMusicAlbumData(albumIdOverride?: number) {
    musicFetchError = '';
    adminError = '';
    adminMessage = '';
    if (!canFetchMusicAlbumData()) {
      musicFetchError = 'Enter an album title and artist first.';
      return;
    }

    const lookupRevision = adminLookupRevision;
    const lookupDraft = JSON.stringify(adminForm);
    musicFetchBusy = true;
    try {
      const title = (adminForm.title ?? '').trim();
      const artist = (adminForm.artist ?? '').trim();
      const response = await fetch(apiPath('/api/deezer/music-data'), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify({
          title,
          artist,
          album_id: albumIdOverride ?? null,
          ...(adminForm.notes ? { notes: adminForm.notes } : {}),
        }),
      });

      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        adminError = 'Session expired. Log in again.';
        return;
      }

      const data = await response.json().catch(() => null);
      if (lookupRevision !== adminLookupRevision || JSON.stringify(adminForm) !== lookupDraft) {
        musicFetchError = 'The form changed during lookup; fetched data was not applied.';
        return;
      }
      if (!response.ok) {
        musicFetchError = data?.detail || `Deezer request failed (${response.status}).`;
        if (response.status === 409 && title) {
          await searchMusicAlbumSuggestions(title);
        }
        return;
      }

      const nextGenre = typeof data?.genre === 'string' ? data.genre.trim() : '';
      adminForm = {
        ...adminForm,
        title: adminForm.title || data?.title || '',
        artist: data?.artist ?? adminForm.artist,
        musicGenre: nextGenre || adminForm.musicGenre,
        release_date: normalizeDateForInput(data?.release_date) || adminForm.release_date,
        year_released: data?.year_released ? String(data.year_released) : adminForm.year_released,
        cover_image: data?.coverImage ?? adminForm.cover_image,
        notes: adminForm.notes || data?.notes || '',
      };
      adminMessage = data?.status_note || 'Music data loaded from Deezer.';
    } catch {
      musicFetchError = 'Could not fetch music data from Deezer.';
    } finally {
      musicFetchBusy = false;
    }
  }

  function closeMusicAlbumSuggestions() {
    musicAlbumSuggestionsOpen = false;
    musicAlbumSuggestions = [];
  }

  async function searchMusicAlbumSuggestions(query: string, requestId = ++musicAlbumSuggestionsRequestId) {
    musicAlbumSuggestionsBusy = true;
    try {
      const artist = (adminForm.artist ?? '').trim();
      const response = await fetch(apiPath('/api/deezer/search'), {
        method: 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify({ title: query, artist: artist || null }),
      });
      if (requestId !== musicAlbumSuggestionsRequestId) return;
      const data = await response.json();
      if (requestId !== musicAlbumSuggestionsRequestId) return;
      if (!response.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : `Album search failed (${response.status}).`);
      }
      musicAlbumSuggestions = Array.isArray(data?.results) ? data.results : [];
      musicAlbumSuggestionsOpen = musicAlbumSuggestions.length > 0;
      if (!musicAlbumSuggestions.length) titleSuggestionsError = 'No albums found. Refine the title or enter details manually.';
    } catch (error) {
      if (requestId === musicAlbumSuggestionsRequestId) {
        musicAlbumSuggestions = [];
        titleSuggestionsError = error instanceof Error ? error.message : 'Album search failed.';
      }
    } finally {
      if (requestId === musicAlbumSuggestionsRequestId) {
        musicAlbumSuggestionsBusy = false;
      }
    }
  }

  async function selectMusicAlbumSuggestion(suggestion: { title: string; artist: string; album_id: number; cover: string }) {
    musicAlbumSuggestionsRequestId += 1;
    musicAlbumSuggestionsBusy = false;
    titleSuggestionsError = '';
    adminForm = {
      ...adminForm,
      title: adminForm.title || suggestion.title,
      artist: suggestion.artist || adminForm.artist,
    };
    closeMusicAlbumSuggestions();
    await fetchMusicAlbumData(suggestion.album_id);
  }

  function applyMusicReleaseData(data: MusicReleaseData, image: string | null, tags: string[]) {
    adminForm = {
      ...adminForm,
      musicGenre: normalizeSelectionValues([...splitDelimitedValues(adminForm.musicGenre), ...splitDelimitedValues(data.genre)]).join(', '),
      tags: normalizeSelectionValues([...splitDelimitedValues(adminForm.tags), ...tags]).join(', '),
      release_date: normalizeDateForInput(data.release_date) || adminForm.release_date,
      year_released: data.year_released ? String(data.year_released) : adminForm.year_released,
      cover_image: image || adminForm.cover_image,
      notes: adminForm.notes.includes(data.source_url) ? adminForm.notes
        : [adminForm.notes.trim(), data.notes].filter(Boolean).join('\n\n'),
    };
    adminMessage = data.status_note || 'Selected release applied to draft. Review fields, then save.';
  }

  function mediaHeaders() {
    return {
      Authorization: `Bearer ${adminToken}`,
      'Content-Type': 'application/json',
    };
  }

  function buildAdminFilteredList() {
    let filtered = allMedia;

    if (adminSearchQuery.trim()) {
      const q = adminSearchQuery.toLowerCase();
      filtered = filtered.filter((item) => item.title.toLowerCase().includes(q));
    }

    if (adminSearchCategory !== 'All') {
      filtered = filtered.filter((item) => item.category === adminSearchCategory);
    }

    if (adminSearchPlatform !== 'All') {
      filtered = filtered.filter((item) => item.platform === adminSearchPlatform);
    }

    return filtered;
  }

  function getAdminListPage() {
    const start = adminListPage * adminListItemsPerPage;
    return adminFilteredMedia.slice(start, start + adminListItemsPerPage);
  }

  function currentHistoryState(): HistoryState {
    return {
      stage,
      category,
      console: selectedConsole,
      itemId: selectedItem?.id ?? null,
      page,
    };
  }

  function navigationUrl() {
    const url = new URL(window.location.href);
    url.searchParams.delete('item');
    return `${url.pathname}${url.search}${url.hash}`;
  }

  function cancelSharedItemLoad() {
    sharedItemRequestId += 1;
    sharedItemAbort?.abort();
    sharedItemAbort = null;
    sharedItemLoading = false;
    sharedItemError = '';
  }

  async function loadSharedItem(token: string, targetPage = 0) {
    cancelMediaLoad();
    cancelSharedItemLoad();
    const requestId = sharedItemRequestId;
    const controller = new AbortController();
    sharedItemAbort = controller;
    sharedItemRetryToken = token;
    sharedItemLoading = true;
    try {
      const response = await fetch(apiPath(`/api/shared-media/${token}`), { signal: controller.signal });
      if (response.status === 404) throw new Error('This item is no longer available.');
      if (!response.ok) throw new Error(`Could not load this item (${response.status}).`);
      const item: unknown = await response.json();
      if (!isCollectionItem(item) || (item.category !== 'Games' && item.category !== 'Music')) {
        throw new Error('The server returned an invalid item.');
      }
      if (requestId !== sharedItemRequestId) return;
      category = item.category;
      selectedConsole = item.category === 'Games' ? item.platform : null;
      selectedWishlistItem = null;
      selectedWishlistConsole = null;
      libraryView = 'owned';
      selectedItem = applyLocalStarRatingOverrides([item])[0];
      stage = 'details';
      page = targetPage;
      pageDirection = 0;
      bootTextVisible = true;
      shareLinkMessage = '';
      sharedItemLoading = false;
      sharedItemAbort = null;
      history.replaceState(currentHistoryState(), '', window.location.href);
      void loadMedia(category, selectedConsole, false);
    } catch (error) {
      if (requestId !== sharedItemRequestId) return;
      console.error('Could not open shared item:', error);
      sharedItemLoading = false;
      sharedItemAbort = null;
      sharedItemError = error instanceof Error ? error.message : 'Could not load this item.';
    }
  }

  function leaveSharedItem() {
    cancelMediaLoad();
    cancelSharedItemLoad();
    sharedItemRetryToken = null;
    stage = 'boot';
    category = null;
    selectedConsole = null;
    selectedItem = null;
    selectedWishlistItem = null;
    libraryView = 'owned';
    page = 0;
    const state = currentHistoryState();
    history.replaceState(state, '', navigationUrl());
    localStorage.setItem(BOOT_VISITED_KEY, 'true');
    void queueBootStart();
  }

  async function copyItemLink(item: MediaItem) {
    const transitionId = navigationTransitionId;
    const isCurrentItem = () => transitionId === navigationTransitionId
      && stage === 'details' && detailItem?.id === item.id && !detailIsWishlist;
    shareLinkMessage = '';
    let url: URL;
    try {
      const response = await fetch(apiPath(`/api/media/${item.id}/share-link`), { method: 'POST' });
      if (!response.ok) throw new Error(`Could not create item link (${response.status}).`);
      const data: unknown = await response.json();
      if (!data || typeof data !== 'object' || !('token' in data)
        || typeof data.token !== 'string' || !/^[a-f0-9]{32}$/.test(data.token)) {
        throw new Error('The server returned an invalid item link.');
      }
      if (!isCurrentItem()) return;
      url = new URL(window.location.pathname, window.location.origin);
      url.searchParams.set('item', data.token);
      const address = new URL(window.location.href);
      address.searchParams.set('item', data.token);
      history.replaceState(currentHistoryState(), '', address);
    } catch (error) {
      console.error('Could not create item link:', error);
      if (isCurrentItem()) shareLinkMessage = 'Could not create link. Try again.';
      return;
    }
    try {
      await navigator.clipboard.writeText(url.href);
      if (isCurrentItem()) shareLinkMessage = 'Link copied.';
    } catch (error) {
      console.error('Could not copy item link:', error);
      if (isCurrentItem()) shareLinkMessage = 'Could not copy. Use the address in your browser.';
    }
  }

  async function fadeBootAudio(duration: number) {
    const video = bootVideoRef;
    if (!video || video.paused) return;
    const start = video.volume || 1;
    const steps = 16;
    for (let i = 0; i < steps; i += 1) {
      const progress = (i + 1) / steps;
      video.volume = Math.max(0, start * (1 - progress));
      await sleep(duration / steps);
    }
    video.volume = 0;
  }

  async function fadeInBootAudio(duration: number) {
    const video = bootVideoRef;
    if (!video || video.paused || video.muted) return;
    const start = Math.max(0, video.volume);
    const steps = 16;
    for (let i = 0; i < steps; i += 1) {
      const progress = (i + 1) / steps;
      video.volume = Math.min(1, start + ((1 - start) * progress));
      await sleep(duration / steps);
    }
    video.volume = 1;
  }

  async function returnToBootSmooth() {
    if (navigationBlocked()) return;

    const transitionId = ++navigationTransitionId;
    isTransitioning = true;
    transitionSourceStage = stage;
    transitionToBlack = true;
    transitionOverlay = true;
    transitionOpacity = 0;

    await tick();
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    transitionOpacity = 1;
    await sleep(reducedMotion ? 0 : ZOOM_TRANSITION_MS);
    if (transitionId !== navigationTransitionId) return;

    if (stage === 'library') cancelMediaLoad();
    stage = 'boot';
    category = null;
    selectedConsole = null;
    selectedItem = null;
    resetLibraryPage();
    bootStartAt = 0;
    bootResumeAtSix = true;
    bootRevealAt = 9;
    bootTextVisible = false;
    bootStarted = false;
    bootAudioFadeInMs = 1000;
    clearBootRescueTimer();
    clearBootPlaybackRetry();
    clearBootHardFailTimer();

    const newState: HistoryState = { stage: 'boot', category: null, console: null, itemId: null, page: 0 };
    history.pushState(newState, '', navigationUrl());

    await tick();
    if (transitionId !== navigationTransitionId) return;
    transitionOverlay = false;
    transitionOpacity = 0;
    transitionToBlack = false;
    isTransitioning = false;
    transitionSourceStage = null;

    void queueBootStart();
  }

  async function transitionTo(next: HistoryState, options: { fadeMs?: number; audioFadeMs?: number; zoomConsole?: string | null; zoomItemId?: number | null; replace?: boolean } = {}) {
    if (navigationBlocked()) return;
    const transitionId = ++navigationTransitionId;
    const fadeMs = options.fadeMs ?? ZOOM_TRANSITION_MS;
    const half = reducedMotion ? 0 : Math.max(120, Math.floor(fadeMs / 2));

    isTransitioning = true;
    transitionSourceStage = stage;
    transitionOverlay = true;
    transitionOpacity = 1;
    launchConsoleName = options.zoomConsole ?? null;
    launchItemId = options.zoomItemId ?? null;

    if (options.audioFadeMs && options.audioFadeMs > 0) {
      void fadeBootAudio(options.audioFadeMs);
    }

    await tick();
    await sleep(half);
    if (transitionId !== navigationTransitionId) return;

    if (stage === 'library' && next.stage !== 'library' && next.stage !== 'details') cancelMediaLoad();
    if (options.replace) {
      history.replaceState(next, '', navigationUrl());
    } else {
      history.pushState(next, '', navigationUrl());
    }

    stage = next.stage;
    category = next.category;
    selectedConsole = next.console;
    selectedItem = next.itemId ? allMedia.find((item) => item.id === next.itemId)
      ?? media.find((item) => item.id === next.itemId) ?? null : null;
    pageDirection = 0;
    page = next.page;
    bootTextVisible = stage !== 'boot';
    if (stage !== 'boot') {
      clearBootRescueTimer();
      clearBootPlaybackRetry();
      clearBootHardFailTimer();
    }

    await tick();
    await sleep(half);
    if (transitionId !== navigationTransitionId) return;

    transitionOpacity = 0;
    await sleep(reducedMotion ? 0 : 120);
    if (transitionId !== navigationTransitionId) return;

    transitionOverlay = false;
    isTransitioning = false;
    transitionSourceStage = null;
    launchConsoleName = null;
    launchItemId = null;
  }

  async function loadCollectionOverview() {
    const requestId = ++overviewLoadRequestId;
    overviewLoadAbort?.abort();
    const controller = new AbortController();
    overviewLoadAbort = controller;
    overviewLoadState = 'loading';
    try {
      const response = await fetch(apiPath('/api/collection/overview'), { signal: controller.signal });
      if (!response.ok) throw new Error(`Collection overview request failed (${response.status}).`);
      const data: unknown = await response.json();
      if (!isCollectionOverview(data)) throw new Error('Invalid collection overview.');
      if (requestId !== overviewLoadRequestId) return;
      collectionOverview = data;
      overviewLoadState = 'ready';
    } catch (error) {
      if (requestId !== overviewLoadRequestId) return;
      console.error('Could not load collection overview:', error);
      overviewLoadState = 'error';
    } finally {
      if (requestId === overviewLoadRequestId) overviewLoadAbort = null;
    }
  }

  async function loadAllMedia() {
    void loadCollectionOverview();
    const requestId = ++allMediaLoadRequestId;
    allMediaLoadAbort?.abort();
    const controller = new AbortController();
    allMediaLoadAbort = controller;
    allMediaLoadState = 'loading';
    try {
      const data = await fetchCollection(new URLSearchParams(), () => requestId === allMediaLoadRequestId, apiPath, controller.signal);
      if (!data || requestId !== allMediaLoadRequestId) return;
      allMedia = applyLocalStarRatingOverrides(mediaWithArtworkUrls(data, apiPath));
      allMediaLoadState = 'ready';
    } catch (error) {
      if (requestId !== allMediaLoadRequestId) return;
      console.error('Could not load collection management data:', error);
      allMediaLoadState = 'error';
    } finally {
      if (requestId === allMediaLoadRequestId) allMediaLoadAbort = null;
    }
  }

  function cancelMediaLoad() {
    mediaLoadRequestId += 1;
    mediaLoadAbort?.abort();
    mediaLoadAbort = null;
    visiblePageRequestId += 1;
    visiblePageAbort?.abort();
    visiblePageAbort = null;
    visiblePageLoading = false;
    visiblePageKey = '';
    collectionIndexReady = false;
    libraryLoading = false;
  }

  async function loadVisiblePage(entries: CollectionIndexItem[], key: string) {
    const requestId = ++visiblePageRequestId;
    visiblePageAbort?.abort();
    visiblePageKey = key;
    media = [];
    if (!entries.length) {
      visiblePageAbort = null;
      visiblePageLoading = false;
      return;
    }
    const controller = new AbortController();
    visiblePageAbort = controller;
    visiblePageLoading = true;
    try {
      const items = await fetchVisibleCollectionPage(entries, apiPath, controller.signal);
      if (requestId !== visiblePageRequestId) return;
      media = applyLocalStarRatingOverrides(items);
    } catch (error) {
      if (requestId !== visiblePageRequestId) return;
      console.error('Could not load library page:', error);
      libraryLoadError = 'Could not load your library. Check your connection and try again.';
    } finally {
      if (requestId === visiblePageRequestId) {
        visiblePageAbort = null;
        visiblePageLoading = false;
      }
    }
  }

  async function loadMedia(nextCategory: Category | null = category, nextConsole: string | null = selectedConsole, resetPage = true) {
    cancelMediaLoad();
    const requestId = mediaLoadRequestId;
    libraryLoadError = '';

    if (!nextCategory) {
      libraryLoading = false;
      media = [];
      return;
    }

    libraryLoading = true;

    // Clear stale library items immediately so the previous console does not flash.
    media = [];
    collectionIndex = [];
    brokenCoverIds = new Set();
    brokenSpineIds = new Set();
    brokenDiscIds = new Set();

    if (libraryView === 'wishlist') {
      media = nextCategory === 'Music'
        ? [...musicWishlist]
        : gameWishlist.filter((item) => item.platform === nextConsole);
      libraryLoading = false;
      resetLibraryPage();
      librarySearch = '';
      librarySearchOpen = false;
      libraryPlayersFilter = null;
      playersDropdownOpen = false;
      libraryStarFilter = null;
      starDropdownOpen = false;
      return;
    }

    const params = new URLSearchParams();
    params.set('category', nextCategory);
    if (nextCategory === 'Games' && nextConsole) {
      params.set('platform', nextConsole);
    }

    const controller = new AbortController();
    mediaLoadAbort = controller;
    try {
      const data = await fetchCollectionIndex(params, apiPath, controller.signal);
      if (requestId !== mediaLoadRequestId) return;

      collectionIndex = data;
      collectionIndexReady = true;
      libraryLoading = false;
      if (resetPage) {
        resetLibraryPage();
        librarySearch = '';
        librarySearchOpen = false;
        libraryPlayersFilter = null;
        playersDropdownOpen = false;
        libraryStarFilter = null;
        starDropdownOpen = false;
      }
    } catch (error) {
      if (requestId !== mediaLoadRequestId) return;
      console.error('Could not load library:', error);
      libraryLoading = false;
      libraryLoadError = 'Could not load your library. Check your connection and try again.';
    } finally {
      if (requestId === mediaLoadRequestId) mediaLoadAbort = null;
    }
  }

  function unlockBootAudio() {
    if (!bootVideoRef) return;
    setBootMuted(false);
    if (bootVideoRef.paused) {
      void bootVideoRef.play().catch(() => {
        // Ignore autoplay restrictions until the next user gesture.
      });
    }
  }

  function clearBootRescueTimer() {
    if (bootRescueTimeout) {
      clearTimeout(bootRescueTimeout);
      bootRescueTimeout = null;
    }
  }

  function clearBootPlaybackRetry() {
    if (bootPlaybackRetryInterval) {
      clearInterval(bootPlaybackRetryInterval);
      bootPlaybackRetryInterval = null;
    }
  }

  function clearBootHardFailTimer() {
    if (bootHardFailTimeout) {
      clearTimeout(bootHardFailTimeout);
      bootHardFailTimeout = null;
    }
  }

  function revealBootOptions(options: { markError?: boolean; resetStarted?: boolean } = {}) {
    if (options.markError) {
      bootError = true;
    }
    if (options.resetStarted) {
      bootStarted = false;
    }
    bootTextVisible = true;
    bootResumeAtSix = false;
    clearBootRescueTimer();
    clearBootPlaybackRetry();
    clearBootHardFailTimer();
  }

  function tryBootVideoFailover() {
    if (stage !== 'boot' || bootTextVisible) return false;
    if (bootSourceIndex >= BOOT_VIDEO_SOURCES.length - 1) return false;

    bootSourceIndex += 1;
    bootVideoSource = BOOT_VIDEO_SOURCES[bootSourceIndex] ?? bootVideoSource;
    bootError = false;
    bootStarted = false;

    clearBootRescueTimer();
    clearBootPlaybackRetry();
    clearBootHardFailTimer();

    if (bootVideoRef) {
      bootVideoRef.load();
    }

    void queueBootStart();
    return true;
  }

  function armBootHardFailTimer() {
    clearBootHardFailTimer();
    bootHardFailTimeout = setTimeout(() => {
      if (stage !== 'boot' || bootTextVisible) return;
      bootError = !bootVideoRef || bootVideoRef.readyState < 1;
      if (tryBootVideoFailover()) return;
      revealBootOptions({ resetStarted: true });
    }, BOOT_HARD_FAIL_OPEN_MS);
  }

  function armBootRescueTimer() {
    clearBootRescueTimer();
    const observedTime = bootVideoRef?.currentTime ?? 0;
    bootRescueTimeout = setTimeout(() => {
      if (stage !== 'boot' || bootTextVisible) return;

      if (
        bootVideoRef
        && !bootVideoRef.error
        && bootVideoRef.readyState >= 2
        && bootVideoRef.currentTime > observedTime + 0.15
      ) {
        armBootRescueTimer();
        return;
      }

      bootError = !bootVideoRef || bootVideoRef.readyState < 1;
      if (tryBootVideoFailover()) return;
      revealBootOptions({ resetStarted: true });
    }, BOOT_RESCUE_TIMEOUT_MS);
  }

  function armBootPlaybackRetry() {
    clearBootPlaybackRetry();
    bootPlaybackRetryInterval = setInterval(() => {
      if (stage !== 'boot' || bootTextVisible || !bootVideoRef) {
        clearBootPlaybackRetry();
        return;
      }

      if (!bootVideoRef.paused) return;
      if (bootVideoRef.error || bootVideoRef.readyState < 2) return;

      void bootVideoRef.play().catch(() => {
        // Ignore transient autoplay-policy or buffering failures and retry.
      });
    }, 1200);
  }

  async function startBoot() {
    if (!bootVideoRef || bootStarted) return;
    bootStarted = true;
    armBootRescueTimer();
    armBootPlaybackRetry();
    armBootHardFailTimer();

    const video = bootVideoRef;
    try {
      video.setAttribute('webkit-playsinline', 'true');
      bootError = false;
      if (video.readyState < 1) {
        await new Promise<void>((resolve) => {
          video.addEventListener('loadedmetadata', () => resolve(), { once: true });
        });
      }
      if (stage !== 'boot' || video !== bootVideoRef) return;

      const startAt = Math.max(0, bootResumeAtSix ? BOOT_SKIP_TIME : bootStartAt);
      video.currentTime = startAt;
      const shouldFadeAudioIn = bootAudioFadeInMs > 0;
      video.volume = shouldFadeAudioIn ? 0 : 1;

      setBootMuted(bootMuted);
      try {
        await video.play();
      } catch {
        setBootMuted(true);
        await video.play();
      }

      if (shouldFadeAudioIn && !video.muted) {
        void fadeInBootAudio(bootAudioFadeInMs);
      }

      bootAudioFadeInMs = 0;
    } catch {
      bootError = true;
      bootTextVisible = true;
      bootStarted = false;
      clearBootRescueTimer();
      clearBootPlaybackRetry();
      clearBootHardFailTimer();
    }
  }

  function skipBootIntro() {
    if (stage !== 'boot' || bootTextVisible) return;
    bootResumeAtSix = true;
    bootStartAt = BOOT_SKIP_TIME;

    if (!bootVideoRef) {
      revealBootOptions();
      return;
    }

    bootVideoRef.currentTime = BOOT_SKIP_TIME;
    revealBootOptions();

    if (bootVideoRef.paused) {
      void bootVideoRef.play().catch(() => {
        revealBootOptions({ markError: true, resetStarted: true });
      });
    }
  }

  async function queueBootStart() {
    if (reducedMotion) {
      revealBootOptions();
      return;
    }
    armBootRescueTimer();
    armBootPlaybackRetry();
    armBootHardFailTimer();
    for (let attempt = 0; attempt < 20; attempt += 1) {
      await tick();
      if (bootVideoRef) {
        await startBoot();
        return;
      }
      await sleep(25);
    }

    if (stage === 'boot') {
      if (tryBootVideoFailover()) return;
      revealBootOptions({ markError: true, resetStarted: true });
    }
  }

  function isBootSpaceKey(event: KeyboardEvent) {
    return event.code === 'Space' || event.key === ' ' || event.key === 'Spacebar';
  }

  function isBootMuteKey(event: KeyboardEvent) {
    return event.key.toLowerCase() === 'm';
  }

  async function handleBootPick(categoryName: Category) {
    if (stage !== 'boot' || navigationBlocked()) return;
    bootHover = categoryName;
    libraryView = 'owned';
    selectedWishlistConsole = null;
    selectedWishlistItem = null;

    if (categoryName === 'Games') {
      await transitionTo({ stage: 'console', category: 'Games', console: null, itemId: null, page: 0 }, { fadeMs: ZOOM_TRANSITION_MS, audioFadeMs: ZOOM_TRANSITION_MS });
      bootStartAt = 0;
      return;
    }

    media = [];
    void loadMedia('Music', null);
    await transitionTo({ stage: 'library', category: 'Music', console: null, itemId: null, page: 0 }, { fadeMs: ZOOM_TRANSITION_MS, audioFadeMs: ZOOM_TRANSITION_MS });
    bootStartAt = 0;
  }

  function onConsoleSelect(consoleName: string) {
    if (stage !== 'console' || navigationBlocked()) return;
    hoveredConsole = consoleName;
    consoleHeaderIdleVisible = false;
    consoleHeaderHoverVisible = true;
    clearConsoleHeaderSwapTimeout();
    selectedConsole = consoleName;
    if (libraryView === 'wishlist') {
      void loadMedia('Games', consoleName);
      return;
    }

    launchConsoleName = consoleName;

    // Start loading next console's library during transition.
    void loadMedia('Games', consoleName);

    void transitionTo(
      { stage: 'library', category: 'Games', console: consoleName, itemId: null, page: 0 },
      { fadeMs: ZOOM_TRANSITION_MS, audioFadeMs: ZOOM_TRANSITION_MS, zoomConsole: consoleName },
    );
  }

  function openItem(item: MediaItem) {
    if (stage !== 'library' || navigationBlocked()) return;
    detailsManualRotateY = 0;
    detailsSpinPaused = false;
    detailsDragActive = false;
    detailPriceExpanded = false;
    shareLinkMessage = '';
    selectedWishlistItem = isWishlistMediaItem(item) ? item : null;
    selectedItem = item;
    launchItemId = item.id;
    void transitionTo(
      { stage: 'details', category, console: selectedConsole, itemId: item.id, page },
      { fadeMs: ZOOM_TRANSITION_MS, zoomItemId: item.id },
    );
  }

  function closeDetails() {
    if (navigationBlocked()) return;
    closeConfirm();
    selectedWishlistItem = null;
    detailPriceExpanded = false;
    if (detailsInertiaFrame !== null) {
      cancelAnimationFrame(detailsInertiaFrame);
      detailsInertiaFrame = null;
    }
    detailsBoostVelocity = 0;
    if (detailsSpinPauseTimeout) {
      clearTimeout(detailsSpinPauseTimeout);
      detailsSpinPauseTimeout = null;
    }
    backAction();
  }

  function backAction() {
    if (navigationBlocked()) return;
    if (selectedWishlistConsole) {
      closeWishlistConsoleDetails();
      return;
    }

    if (libraryView === 'wishlist') {
      closeWishlistView();
      return;
    }

    if (stage === 'console') {
      void returnToBootSmooth();
      return;
    }

    if (stage === 'library' && category === 'Music') {
      void returnToBootSmooth();
      return;
    }

    if (stage === 'library' && category === 'Games') {
      hoveredConsole = selectedConsole;
      consoleHeaderIdleVisible = false;
      consoleHeaderHoverVisible = true;
      clearConsoleHeaderSwapTimeout();

      // Go directly back to console select, skipping any pagination history entries
      void transitionTo(
        { stage: 'console', category: 'Games', console: selectedConsole, itemId: null, page: 0 },
        { fadeMs: ZOOM_TRANSITION_MS },
      );
      return;
    }

    if (stage === 'details') {
      // Go back to the library page for this console
      void transitionTo(
        { stage: 'library', category, console: selectedConsole, itemId: null, page },
        { fadeMs: ZOOM_TRANSITION_MS, replace: true },
      );
      return;
    }

    history.back();
  }

  function resetAdminForm(category: Category = libraryAdminTab === 'music' ? 'Music' : 'Games') {
    adminLookupRevision += 1;
    launchboxTitleSuggestionsRequestId += 1;
    musicAlbumSuggestionsRequestId += 1;
    if (launchboxTitleSuggestionsTimer) clearTimeout(launchboxTitleSuggestionsTimer);
    if (musicAlbumSuggestionsTimer) clearTimeout(musicAlbumSuggestionsTimer);
    closeLaunchboxTitleSuggestions();
    closeMusicAlbumSuggestions();
    launchboxTitleSuggestionsBusy = musicAlbumSuggestionsBusy = false;
    titleSuggestionsError = '';
    titleSuggestionIndex = -1;
    adminEditingId = null;
    adminContextItem = null;
    adminPublisherChoice = '';
    adminGameGenreChoice = '';
    adminMusicGenreChoice = '';
    adminCustomMusicGenre = '';
    launchboxManualUrl = '';
    adminForm = emptyAdminForm(category);
    wishlistEditingId = null;
  }

  async function focusAdminField(id: string) {
    await tick();
    document.getElementById(id)?.focus();
  }

  function focusAdminTitle() {
    void focusAdminField('admin-item-title');
  }

  function startNewAdminMediaItem() {
    const category: Category = libraryAdminTab === 'wishlists'
      ? wishlistAdminSection === 'music' ? 'Music' : 'Games'
      : libraryAdminTab === 'music' ? 'Music' : 'Games';
    resetAdminForm(category);
    adminForm = {
      ...adminForm,
      platform: category === 'Games' ? selectedConsole ?? 'PlayStation 2' : '',
    };
    wishlistCreating = libraryAdminTab === 'wishlists';
    if (wishlistCreating) {
      wishlistEditingId = 'new';
    } else {
      adminEditingId = -1;
    }
    adminError = '';
    adminMessage = '';
    launchboxFetchError = '';
    musicFetchError = '';
    void focusAdminTitle();
  }

  function loadSystemsFromStorage() {
    const stored = localStorage.getItem('ps2-editable-systems');
    if (stored) {
      try {
        editableSystems = JSON.parse(stored) as EditableSystem[];
      } catch {
        editableSystems = initializeDefaultSystems();
      }
    } else {
      editableSystems = initializeDefaultSystems();
    }
  }

  async function loadSystemsFromAPI() {
    const generation = ++systemLoadGeneration;
    systemLoadState = 'loading';
    try {
      const response = await fetch(apiPath('/api/systems'));
      if (!response.ok) throw new Error(`System request failed (${response.status}).`);
      const systems: unknown = await response.json();
      if (!Array.isArray(systems) || !systems.every(isSystemResponse)
        || new Set(systems.map((system) => system.id)).size !== systems.length) {
        throw new Error('Invalid system list response.');
      }
      if (generation !== systemLoadGeneration) return;
      editableSystems = systems.map((system) => ({
        ...system,
        logoImage: normalizeSystemLogoImage(system.logoImage),
        caseType: system.caseType ?? undefined,
      }));
      hasLoadedSystems = true;
      systemLoadState = 'ready';
      if (systemError === 'Load the current system list before making changes.') systemError = '';
    } catch (error) {
      if (generation !== systemLoadGeneration) return;
      console.error('Could not load systems:', error);
      if (!hasLoadedSystems) {
        try {
          loadSystemsFromStorage();
        } catch (storageError) {
          console.error('Could not load fallback systems:', storageError);
        }
      }
      systemLoadState = 'error';
    }
  }

  function isSystemResponse(value: unknown): value is Omit<EditableSystem, 'caseType'> & { caseType?: EditableSystem['caseType'] | null } {
    if (!value || typeof value !== 'object') return false;
    const system = value as Record<string, unknown>;
    return typeof system.id === 'string' && !!system.id.trim()
      && typeof system.name === 'string' && !!system.name.trim()
      && typeof system.shortName === 'string' && typeof system.logo === 'string'
      && (system.logoImage === null || typeof system.logoImage === 'string')
      && (system.caseType === undefined || system.caseType === null || system.caseType === 'disc' || system.caseType === 'cartridge' || system.caseType === 'hybrid')
      && (system.appearancePreset === undefined || system.appearancePreset === null || typeof system.appearancePreset === 'string')
      && (system.isCartridgeInferred === undefined || typeof system.isCartridgeInferred === 'boolean')
      && (system.displayOrder === undefined || typeof system.displayOrder === 'number');
  }

  function canChangeSystems() {
    if (systemLoadState === 'ready') return true;
    systemError = 'Load the current system list before making changes.';
    return false;
  }

  function initializeDefaultSystems(): EditableSystem[] {
    return [
      { id: 'ps2', name: 'PlayStation 2', shortName: 'PS2', logo: 'PS2',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg', caseType: 'disc', appearancePreset: 'ps2' },
      { id: 'ps3', name: 'PlayStation 3', shortName: 'PS3', logo: 'PS3',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg', caseType: 'disc', appearancePreset: 'ps3' },
      { id: 'ps4', name: 'PlayStation 4', shortName: 'PS4', logo: 'PS4',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg', caseType: 'disc', appearancePreset: 'ps4' },
      { id: 'nds', name: 'Nintendo DS', shortName: 'NDS', logo: 'NDS',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg', caseType: 'cartridge', appearancePreset: 'nds' },
      { id: '3ds', name: 'Nintendo 3DS', shortName: '3DS', logo: '3DS',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg', caseType: 'cartridge', appearancePreset: '3ds' },
      { id: 'gb', name: 'GameBoy', shortName: 'GB', logo: 'GB',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/f/f2/Nintendo_Game_Boy_Logo.svg', caseType: 'cartridge', appearancePreset: 'gb' },
      { id: 'gc', name: 'GameCube', shortName: 'GC', logo: 'GC',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/2/29/Nintendo_GameCube_Official_Logo.svg', caseType: 'disc', appearancePreset: 'gamecube' },
      { id: 'wii', name: 'Wii', shortName: 'Wii', logo: 'Wii',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/b/bc/Wii.svg', caseType: 'disc', appearancePreset: 'wii' },
      { id: 'xbox', name: 'Xbox', shortName: 'XBX', logo: 'XBX',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/0/06/Xbox_wordmark.svg', caseType: 'disc', appearancePreset: 'xbox' },
      { id: 'xbox360', name: 'Xbox 360', shortName: '360', logo: '360',
        logoImage: 'https://upload.wikimedia.org/wikipedia/commons/1/1b/Xbox_360_logo.svg', caseType: 'disc', appearancePreset: 'xbox360' },
    ];
  }

  function persistSystems() {
    localStorage.setItem('ps2-editable-systems', JSON.stringify(editableSystems));
  }

  function inferImageMimeTypeFromBase64(base64Data: string) {
    try {
      const binary = atob(base64Data.trim());
      if (binary.startsWith('\x89PNG\r\n\x1a\n')) return 'image/png';
      if (binary.startsWith('\xff\xd8\xff')) return 'image/jpeg';
      if (binary.startsWith('GIF87a') || binary.startsWith('GIF89a')) return 'image/gif';
      if (binary.startsWith('RIFF') && binary.slice(8, 12) === 'WEBP') return 'image/webp';
      if (binary.includes('<svg') || binary.includes('<?xml')) return 'image/svg+xml';
    } catch {
      return 'image/svg+xml';
    }

    return 'image/png';
  }

  function normalizeSystemLogoImage(logoImage: string | null | undefined) {
    if (!logoImage) return null;
    if (logoImage.startsWith('data:image/')) return logoImage;
    if (logoImage.startsWith('data:')) return logoImage;
    return `data:${inferImageMimeTypeFromBase64(logoImage)};base64,${logoImage}`;
  }

  function normalizeSystemId(name: string) {
    return name
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  async function addSystem() {
    systemError = '';
    if (!canChangeSystems()) return;
    const name = newSystemName.trim();
    if (!name) {
      systemError = 'System name is required.';
      return;
    }
    const exists = editableSystems.some((item) => item.name.toLowerCase() === name.toLowerCase());
    if (exists) {
      systemError = 'System already exists.';
      return;
    }
    const id = normalizeSystemId(name);
    if (!id) {
      systemError = 'System name must contain letters or numbers.';
      return;
    }
    
    try {
      const response = await fetch(apiPath('/api/systems'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${adminToken}` },
        body: JSON.stringify({
          id,
          name,
          shortName: name.slice(0, 3).toUpperCase(),
          logo: name.slice(0, 3).toUpperCase(),
          logoImageUrl: newSystemIcon.trim() || '',
          caseType: newSystemCaseType || undefined,
        }),
      });
      if (response.ok) {
        await loadSystemsFromAPI();
        newSystemName = '';
        newSystemIcon = '';
        newSystemCaseType = '';
        void focusAdminField('new-system-name');
      } else {
        const error = await response.json();
        systemError = error.detail || 'Failed to add system';
      }
    } catch (error) {
      systemError = `Error adding system: ${error}`;
    }
  }

  async function removeSystem(systemId: string) {
    if (!canChangeSystems()) return;
    const removedSystem = editableSystems.find((s) => s.id === systemId);
    try {
      const response = await fetch(apiPath(`/api/systems/${encodeURIComponent(systemId)}`), {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${adminToken}` },
      });
      if (response.ok) {
        if (removedSystem && selectedConsole === removedSystem.name) {
          selectedConsole = null;
          if (stage === 'library' && category === 'Games') {
            stage = 'console';
          }
        }
        await loadSystemsFromAPI();
      } else {
        const error = await response.json().catch(() => null);
        const detail = typeof error?.detail === 'string' && error.detail.trim()
          ? error.detail
          : response.statusText || `Request failed (${response.status})`;
        systemError = detail;
      }
    } catch (error) {
      systemError = `Error deleting system: ${error}`;
    }
  }

  async function updateSystem(systemId: string, updates: Partial<EditableSystem> & { caseType?: EditableSystem['caseType'] | '' }) {
    if (!canChangeSystems()) return;
    try {
      const system = editableSystems.find((s) => s.id === systemId);
      if (!system) return;

      const response = await fetch(apiPath(`/api/systems/${encodeURIComponent(systemId)}`), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${adminToken}` },
        body: JSON.stringify({
          name: updates.name || system.name,
          shortName: updates.shortName || system.shortName,
          logo: updates.logo || system.logo,
          logoImageUrl: updates.logoImage || '',
          caseType: updates.caseType ? updates.caseType : 'auto',
        }),
      });
      if (response.ok) {
        await loadSystemsFromAPI();
        const newName = updates.name?.trim() || system.name;
        if (newName !== system.name) {
          if (selectedConsole === system.name) selectedConsole = newName;
          if (adminSearchPlatform === system.name) adminSearchPlatform = newName;
          if (selectedItem?.category === 'Games' && selectedItem.platform === system.name && !isWishlistMediaItem(selectedItem)) {
            selectedItem = { ...selectedItem, platform: newName };
          }
          await Promise.all([loadAllMedia(), loadGameWishlistFromServer()]);
          if (stage === 'library' && category === 'Games') await loadMedia(category, selectedConsole);
          if (gameWishlist.some((item) => item.platform === system.name)) {
            systemError = 'Some local or pending game wish-list entries still use the old system name. Review their platforms and any sync conflicts.';
          } else if (gameWishlistLoadError) {
            systemError = 'System renamed, but the game wish list could not be refreshed. Review it after reconnecting.';
          }
        }
      } else {
        const error = await response.json();
        systemError = error.detail || 'Failed to update system';
      }
    } catch (error) {
      systemError = `Error updating system: ${error}`;
    }
  }

  function startEditSystem(systemId: string) {
    const system = editableSystems.find((s) => s.id === systemId);
    if (system) {
      editingSystemId = systemId;
      editingSystemName = system.name;
      editingSystemIcon = system.logoImage || '';
      editingSystemCaseType = (system.caseType as '' | 'disc' | 'cartridge' | 'hybrid') ?? '';
    }
  }

  function cancelEditSystem() {
    editingSystemId = null;
    editingSystemName = '';
    editingSystemIcon = '';
    editingSystemCaseType = '';
  }

  let draggedSystemId: string | null = null;

  function handleSystemDragStart(event: DragEvent, systemId: string) {
    draggedSystemId = systemId;
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move';
    }
  }

  function handleSystemDragOver(event: DragEvent) {
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'move';
    }
  }

  async function handleSystemDrop(event: DragEvent, targetSystemId: string) {
    event.preventDefault();
    if (!canChangeSystems()) {
      draggedSystemId = null;
      return;
    }
    if (!draggedSystemId || draggedSystemId === targetSystemId) {
      draggedSystemId = null;
      return;
    }

    const draggedIndex = editableSystems.findIndex((s) => s.id === draggedSystemId);
    const targetIndex = editableSystems.findIndex((s) => s.id === targetSystemId);

    if (draggedIndex === -1 || targetIndex === -1) {
      draggedSystemId = null;
      return;
    }

    // Reorder locally
    const newSystems = [...editableSystems];
    const [draggedSystem] = newSystems.splice(draggedIndex, 1);
    newSystems.splice(targetIndex, 0, draggedSystem);
    editableSystems = newSystems;

    // Persist new order to backend
    try {
      const response = await fetch(apiPath('/api/systems/reorder'), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${adminToken}` },
        body: JSON.stringify({
          order: editableSystems.map((s) => s.id),
        }),
      });
      if (!response.ok) {
        systemError = 'Could not save the new system order. Reloading previous order.';
        await loadSystemsFromAPI();
      }
    } catch (error) {
      console.warn('Failed to persist system order:', error);
      systemError = 'Could not save the new system order. Reloading previous order.';
      await loadSystemsFromAPI();
    }

    draggedSystemId = null;
  }

  function handleSystemDragEnd() {
    draggedSystemId = null;
  }

  function saveEditSystem() {
    if (!canChangeSystems()) return;
    if (!editingSystemId) return;
    const name = editingSystemName.trim();
    if (!name) {
      systemError = 'System name is required.';
      return;
    }
    const isDuplicate = editableSystems.some(
      (s) => s.id !== editingSystemId && s.name.toLowerCase() === name.toLowerCase(),
    );
    if (isDuplicate) {
      systemError = 'System name already in use.';
      return;
    }
    updateSystem(editingSystemId, {
      name,
      logoImage: editingSystemIcon.trim() || null,
      caseType: editingSystemCaseType || undefined,
    });
    cancelEditSystem();
    systemError = '';
  }

  async function handleLogoUpload(event: Event, isNewSystem: boolean = false) {
    const target = event.target as HTMLInputElement;
    const file = target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
      const result = e.target?.result as string;
      if (isNewSystem) {
        newSystemIcon = result;
      } else {
        editingSystemIcon = result;
      }
    };
    reader.readAsDataURL(file);
  }

  function canFetchSystemLogo(isNewSystem: boolean = false) {
    const name = isNewSystem ? newSystemName : editingSystemName;
    return name.trim().length > 0;
  }

  function resolveKnownSystemLogoUrl(systemName: string) {
    const key = normalizeConsoleKey(systemName);
    const knownLogos: Record<string, string> = {
      ps2: 'https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg',
      playstation2: 'https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg',
      ps3: 'https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg',
      playstation3: 'https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg',
      ps4: 'https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg',
      playstation4: 'https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg',
      nds: 'https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg',
      nintendods: 'https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg',
      '3ds': 'https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg',
      nintendo3ds: 'https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg',
      gb: 'https://upload.wikimedia.org/wikipedia/commons/f/f2/Nintendo_Game_Boy_Logo.svg',
      gameboy: 'https://upload.wikimedia.org/wikipedia/commons/f/f2/Nintendo_Game_Boy_Logo.svg',
      gc: 'https://upload.wikimedia.org/wikipedia/commons/2/29/Nintendo_GameCube_Official_Logo.svg',
      gamecube: 'https://upload.wikimedia.org/wikipedia/commons/2/29/Nintendo_GameCube_Official_Logo.svg',
      wii: 'https://upload.wikimedia.org/wikipedia/commons/b/bc/Wii.svg',
      xbox: 'https://upload.wikimedia.org/wikipedia/commons/0/06/Xbox_wordmark.svg',
      xbox360: 'https://upload.wikimedia.org/wikipedia/commons/1/1b/Xbox_360_logo.svg',
    };

    if (knownLogos[key]) return knownLogos[key];
    for (const [lookupKey, url] of Object.entries(knownLogos)) {
      if (lookupKey.includes(key) || key.includes(lookupKey)) return url;
    }
    return null;
  }

  async function imageUrlToDataUri(imageUrl: string) {
    const response = await fetch(imageUrl);
    if (!response.ok) {
      throw new Error('Image request failed');
    }
    const blob = await response.blob();
    return await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = () => reject(new Error('Could not read image data'));
      reader.readAsDataURL(blob);
    });
  }

  async function fetchSystemLogoFromKnownSources(systemName: string) {
    const logoUrl = resolveKnownSystemLogoUrl(systemName);
    if (!logoUrl) return null;
    return await imageUrlToDataUri(logoUrl);
  }

  async function fetchSystemLogo(isNewSystem: boolean = false) {
    if (systemLogoFetchBusy) return;
    systemLogoFetchError = '';
    systemError = '';

    const name = (isNewSystem ? newSystemName : editingSystemName).trim();
    if (!name) {
      systemLogoFetchError = 'Enter a system name first.';
      return;
    }

    systemLogoFetchBusy = true;
    try {
      const apiEndpoints = ['/api/logo/system-data', '/api/system-logo-data', '/api/systems/logo-data'];
      let logoImage: string | null = null;
      let apiError = '';

      for (const endpoint of apiEndpoints) {
        const response = await fetch(apiPath(endpoint), {
          method: 'POST',
          headers: mediaHeaders(),
          body: JSON.stringify({ name }),
        });

        if (response.status === 401) {
          adminToken = '';
          localStorage.removeItem('ps2-admin-token');
          systemError = 'Session expired. Log in again.';
          return;
        }

        const data = await response.json().catch(() => null);
        if (response.ok && typeof data?.logoImage === 'string') {
          logoImage = data.logoImage;
          break;
        }
        apiError = data?.detail ?? apiError;
      }

      if (!logoImage) {
        logoImage = await fetchSystemLogoFromKnownSources(name);
      }

      if (!logoImage) {
        systemLogoFetchError = apiError || 'Could not fetch system logo image.';
        return;
      }

      if (isNewSystem) {
        newSystemIcon = logoImage;
      } else {
        editingSystemIcon = logoImage;
      }
    } catch {
      systemLogoFetchError = 'Could not fetch system logo image.';
    } finally {
      systemLogoFetchBusy = false;
    }
  }

  async function handleGameArtUpload(event: Event, field: GameArtField) {
    const target = event.target as HTMLInputElement;
    const file = target.files?.[0];
    if (!file) return;

    if (!file.type.startsWith('image/')) {
      adminError = 'Please upload an image file.';
      target.value = '';
      return;
    }

    const reader = new FileReader();
    reader.onload = (e) => {
      const result = e.target?.result as string;
      adminForm = {
        ...adminForm,
        [field]: result,
      } as AdminForm;
      adminError = '';
      launchboxFetchError = '';
      musicFetchError = '';
      if (field === 'cover_image') {
        adminMessage = adminForm.category === 'Music' ? 'Custom album art loaded.' : 'Custom box art loaded.';
      } else if (field === 'spine_image') {
        adminMessage = 'Custom spine art loaded.';
      } else {
        adminMessage = 'Custom disc/cart art loaded.';
      }
    };
    reader.readAsDataURL(file);
    target.value = '';
  }

  function startAddItem() {
    adminOpen = true;
    adminMode = 'library';
    detailsEditMode = false;
    adminContextItem = null;
    libraryAdminTab = libraryView === 'wishlist' ? 'wishlists' : (category === 'Music' ? 'music' : 'games');
    wishlistAdminSection = stage === 'console' ? 'console' : category === 'Music' ? 'music' : 'games';
    adminSearchCategory = category === 'Music' ? 'Music' : 'Games';
    adminSearchPlatform = category === 'Games' ? (selectedConsole ?? 'All') : 'All';
    adminListPage = 0;
    if (libraryAdminTab === 'wishlists' && wishlistAdminSection === 'console') {
      resetWishlistSystemForm();
      wishlistEditingId = 'new';
      wishlistCreating = true;
      void focusAdminField('wishlist-console-name');
      return;
    }

    startNewAdminMediaItem();
  }

  function toggleAdminPanel() {
    if (!adminOpen && category) {
      adminSearchCategory = category as Category;
      adminSearchPlatform = (category === 'Games' && selectedConsole) ? selectedConsole : 'All';
      adminListPage = 0;
    }
    adminMode = 'hub';
    adminContextItem = null;
    adminOpen = !adminOpen;
    if (adminOpen && adminToken) void loadPriceJobs();
  }

  function openAdminMode(mode: 'systems' | 'library', tab?: AdminLibraryTab, contextItem?: MediaItem) {
    adminOpen = true;
    adminMode = mode;
    adminError = '';
    adminMessage = '';
    if (tab) {
      if (mode === 'library') {
        setLibraryAdminTab(tab);
      } else {
        libraryAdminTab = tab;
      }
    }

    if (mode === 'library' && contextItem) {
      if (tab === 'wishlists' && isWishlistMediaItem(contextItem)) {
        startEditWishlistMedia(contextItem);
      } else {
        startEditItem(contextItem);
      }
      return;
    }

    resetAdminForm(tab === 'music' ? 'Music' : 'Games');
    if (mode === 'systems') {
      void focusAdminField('new-system-name');
    }
  }

    function backToAdminHub() {
      adminMode = 'hub';
      adminContextItem = null;
      adminEditingId = null;
      adminError = '';
      adminMessage = '';
      if (adminToken) void loadPriceJobs();
    }

  function startEditItem(item: MediaItem) {
    adminOpen = true;
    adminMode = 'library';
    libraryAdminTab = item.category === 'Music' ? 'music' : 'games';
    adminContextItem = item;
    adminSearchCategory = item.category === 'Music' ? 'Music' : 'Games';
    adminSearchPlatform = item.category === 'Games' ? (item.platform ?? 'All') : 'All';
    adminListPage = 0;
    adminEditingId = item.id;
    const isGames = item.category === 'Games';
    adminForm = {
      id: item.id,
      title: item.title,
      category: item.category === 'Music' ? 'Music' : 'Games',
      platform: item.platform ?? '',
      publishers: isGames ? splitDelimitedValues(item.publisher) : [],
      gameGenres: isGames ? splitDelimitedValues(item.genres ?? item.genre) : [],
      release_date: normalizeDateForInput(item.release_date) || (item.year_released ? `${item.year_released}-01-01` : ''),
      year_released: item.year_released ? String(item.year_released) : '',
      rating: normalizeGameRating(item.rating),
      players: item.players ? String(item.players) : '',
      cooperative: isGames ? (item.cooperative ?? 'No') : 'No',
      artist: item.artist ?? '',
      musicGenre: item.category === 'Music' ? (item.genres || item.genre) : '',
      tags: item.tags ?? '',
      cover_image: item.cover_image ?? null,
      spine_image: item.spine_image ?? null,
      disc_image: item.disc_image ?? null,
      notes: item.notes ?? '',
      starRating: item.star_rating ?? null,
      ownedEdition: item.owned_edition ?? '',
      manualPrices: {},
      forgetListing: false,
      priceSettings: {},
    };
    adminPublisherChoice = '';
    adminGameGenreChoice = '';
    adminMusicGenreChoice = '';
    adminCustomMusicGenre = '';
    launchboxManualUrl = '';
    wishlistEditingId = null;
  }

  // Returns null when a typed price is not a valid amount.
  function editedPriceData(current: string | null | undefined): { price_data_json?: string } | null {
    const data = parsePriceData(current);
    const manual: Partial<Record<Edition, number>> = {};
    let changed = adminForm.forgetListing;
    const amount = (text: string) => {
      const typed = text.trim().replace(/[$,]/g, '');
      if (!typed) return null;
      return /^(\d+(\.\d*)?|\.\d+)$/.test(typed) ? Math.round(Number(typed) * 100) / 100 : undefined;
    };
    for (const { id } of editionsFor(adminForm.category)) {
      const saved = manualValue(data, id);
      const typed = adminForm.manualPrices[id];
      if (typed === undefined) {
        if (saved !== null) manual[id] = saved;
        continue;
      }
      const value = amount(typed);
      if (value === undefined) return null;
      if (value !== null) manual[id] = value;
      if (value !== saved) changed = true;
    }
    const settings: PriceSettings = {};
    const typedBarcode = adminForm.priceSettings?.barcode;
    if (typedBarcode !== undefined) {
      const barcode = barcodeDigits(typedBarcode);
      if (barcode !== barcodeDigits(typeof data.barcode === 'string' ? data.barcode : '')) {
        settings.barcode = barcode;
        changed = true;
      }
    }
    const typedTarget = adminForm.priceSettings?.target;
    if (typedTarget !== undefined) {
      const target = amount(typedTarget);
      if (target === undefined) return null;
      if (target !== targetPrice(data)) {
        settings.target = target;
        changed = true;
      }
    }
    if (!changed || (adminForm.category !== 'Games' && adminForm.category !== 'Music')) return {};
    return { price_data_json: withManualPrices(current, adminForm.category, manual, adminForm.forgetListing, settings) };
  }

  function barcodeProblem(): string {
    const barcode = barcodeDigits(adminForm.priceSettings?.barcode ?? '');
    return barcode && !/^\d{8,14}$/.test(barcode) ? 'A barcode has 8 to 14 digits.' : '';
  }

  async function saveDetailPriceData(priceDataJson: string): Promise<boolean> {
    if (!detailItem || !adminToken) return false;
    if (detailIsWishlist) {
      if (!selectedWishlistItem) return false;
      return updateWishlistMediaItem(selectedWishlistItem, { ...selectedWishlistItem, price_data_json: priceDataJson });
    }
    const item = detailItem;
    const payload: Omit<MediaItem, GameArtField> & Partial<Pick<MediaItem, GameArtField>> = {
      ...item, price_data_json: priceDataJson,
    };
    omitUnchangedArtwork(payload, item, apiPath);
    try {
      const response = await fetch(apiPath(`/api/media/${item.id}`), {
        method: 'PUT',
        headers: mediaHeaders(),
        body: JSON.stringify(payload),
      });
      if (!response.ok) return false;
      applyOwnedPriceResult(item.id, {
        price_data_json: priceDataJson,
        price_last_fetched_at: item.price_last_fetched_at as string,
      });
      return true;
    } catch {
      return false;
    }
  }

  async function adminLogin() {
    adminBusy = true;
    adminError = '';
    adminMessage = '';
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(apiPath('/api/admin/login'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: adminPassword }),
        signal: controller.signal,
      });
      if (!response.ok) {
        adminError = response.status === 401
          ? 'Incorrect password.'
          : response.status === 429
            ? 'Too many login attempts. Please wait before trying again.'
            : `Admin login failed (${response.status}). Please try again.`;
        return;
      }
      const data = await response.json();
      adminToken = data.token;
      localStorage.setItem('ps2-admin-token', adminToken);
      adminPassword = '';
      adminMessage = 'Admin mode enabled.';
      void loadPriceJobs();
      void syncGameWishlistToServer();
      requestLocalWishlistSync('console');
      requestLocalWishlistSync('music');
      await loadAllMedia();
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        adminError = 'Admin login timed out. Please try again.';
      } else {
        adminError = 'Admin login failed.';
      }
    } finally {
      clearTimeout(timeoutId);
      adminBusy = false;
    }
  }

  async function loadPriceJobs() {
    const token = adminToken;
    const requestId = ++priceJobsRequestId;
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 10000);
    priceJobsBusy = true;
    priceJobsError = '';
    try {
      const response = await fetch(apiPath('/api/admin/price-job-status'), {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      });
      if (!response.ok) throw new Error(`Request failed (${response.status}).`);
      const data: unknown = await response.json();
      if (!data || typeof data !== 'object' || !('worker' in data)
        || (data.worker !== 'disabled' && data.worker !== 'running' && data.worker !== 'stopped')
        || !('jobs' in data) || !Array.isArray(data.jobs) || !data.jobs.every(isPriceJob)
        || new Set(data.jobs.map((job: PriceJob) => job.item_id)).size !== data.jobs.length) {
        throw new Error('Invalid price job status response.');
      }
      if (requestId !== priceJobsRequestId || token !== adminToken) return;
      priceWorkerState = data.worker;
      priceJobs = data.jobs;
      priceJobsLoaded = true;
    } catch (error) {
      if (requestId !== priceJobsRequestId || token !== adminToken) return;
      console.error('Could not load price jobs:', error);
      priceJobs = [];
      priceWorkerState = null;
      priceJobsLoaded = false;
      priceJobsError = 'Could not load price jobs. Check your connection and admin session, then retry.';
    } finally {
      window.clearTimeout(timeoutId);
      if (requestId === priceJobsRequestId) priceJobsBusy = false;
    }
  }

  async function retryPriceJob(itemId: number) {
    const token = adminToken;
    const requestId = ++priceJobsRequestId;
    priceJobsBusy = true;
    priceJobsError = '';
    try {
      const response = await fetch(apiPath(`/api/admin/price-jobs/${itemId}/retry`), {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error(`Retry failed (${response.status}).`);
      if (requestId === priceJobsRequestId && token === adminToken) await loadPriceJobs();
    } catch (error) {
      console.error('Could not retry price job:', error);
      if (requestId === priceJobsRequestId && token === adminToken) {
        priceJobsError = 'Could not retry the price job. Refresh the list and try again.';
      }
    } finally {
      if (requestId === priceJobsRequestId) priceJobsBusy = false;
    }
  }

  async function adminLogout() {
    try {
      await fetch(apiPath('/api/admin/logout'), {
        method: 'POST',
        headers: { Authorization: `Bearer ${adminToken}` },
      });
    } catch {
      // ignore
    }
    adminToken = '';
    priceJobsRequestId += 1;
    priceJobs = [];
    priceJobsLoaded = false;
    priceJobsBusy = false;
    priceJobsError = '';
    priceWorkerState = null;
    localStorage.removeItem('ps2-admin-token');
    adminOpen = false;
    adminMessage = '';
    adminError = '';
    resetAdminForm();
  }

  async function saveAdminItem(continueAdding = false) {
    if (libraryAdminTab === 'wishlists') {
      await saveWishlistItem();
      return;
    }

    adminError = '';
    adminMessage = '';
    if (!adminToken) {
      adminError = 'Login required.';
      return;
    }
    const isGames = adminForm.category === 'Games';
    if (!adminForm.title.trim()) {
      adminError = 'Title is required.';
      return;
    }
    if (isGames && adminForm.gameGenres.length === 0) {
      adminError = 'Select at least one genre for the game.';
      return;
    }
    if (isGames && !adminForm.platform.trim()) {
      adminError = 'Select a platform for the game.';
      return;
    }
    if (!isGames && !adminForm.musicGenre.trim()) {
      adminError = 'Select a genre for the music item.';
      return;
    }

    const normalizedTitle = normalizeGameTitle(adminForm.title);

    const existingItem = adminForm.id !== null && adminContextItem?.id === adminForm.id && !isWishlistMediaItem(adminContextItem)
      ? adminContextItem : null;
    // A price fetch may have run since editing started, so merge into the newest copy.
    const latestItem = allMedia.find((entry) => entry.id === adminForm.id) ?? existingItem;
    const priceData = editedPriceData(latestItem?.price_data_json);
    if (!priceData || barcodeProblem()) {
      adminError = barcodeProblem() || 'Enter prices as numbers, for example 24.99.';
      return;
    }
    const ownedEdition = editionsFor(adminForm.category).some(({ id }) => id === adminForm.ownedEdition)
      ? adminForm.ownedEdition : null;

    adminBusy = true;
    const payload: Omit<MediaItem, 'id' | GameArtField> & Partial<Pick<MediaItem, GameArtField>> = {
      ...createMediaFormPayload(isGames ? 'games' : 'music', existingItem),
      ...priceData,
      owned_edition: ownedEdition,
      title: existingItem && adminForm.title === existingItem.title
        ? existingItem.title : normalizedTitle || adminForm.title.trim(),
    };
    if (existingItem) omitUnchangedArtwork(payload, existingItem, apiPath);

    try {
      const response = await fetch(apiPath(adminForm.id ? `/api/media/${adminForm.id}` : '/api/media'), {
        method: adminForm.id ? 'PUT' : 'POST',
        headers: mediaHeaders(),
        body: JSON.stringify(payload),
      });
      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        adminError = 'Session expired. Log in again.';
        return;
      }
      if (!response.ok) {
        adminError = 'Could not save item.';
        return;
      }
      const savedItem = await response.json().catch(() => null);
      adminMessage = adminForm.id ? 'Item updated.' : 'Item added.';
      const wasDetailsEdit = detailsEditMode;
      const wasCreating = adminEditingId === -1;
      const savedId = adminForm.id;
      resetAdminForm();
      detailsEditMode = false;
      if (savedItem && typeof savedItem === 'object') {
        upsertMediaItem(savedItem as MediaItem);
        if (wasDetailsEdit) {
          selectedItem = savedItem as MediaItem;
        }
      }
      await Promise.all([loadAllMedia(), loadMedia()]);
      if (continueAdding && wasCreating && !wasDetailsEdit) {
        startNewAdminMediaItem();
        adminMessage = 'Item added. Ready for another.';
      }
      if (wasDetailsEdit) {
        adminOpen = false;
        if (savedId !== null) {
          selectedItem = allMedia.find((i) => i.id === savedId) ?? selectedItem;
        }
      }
    } catch {
      adminError = 'Could not save item.';
    } finally {
      adminBusy = false;
    }
  }

  async function deleteAdminItem(item: MediaItem) {
    adminError = '';
    adminMessage = '';
    adminBusy = true;
    try {
      const response = await fetch(apiPath(`/api/media/${item.id}`), {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${adminToken}` },
      });
      if (response.status === 401) {
        adminToken = '';
        localStorage.removeItem('ps2-admin-token');
        adminError = 'Session expired. Log in again.';
        return;
      }
      if (!response.ok) {
        adminError = 'Could not delete item.';
        return;
      }
      if (selectedItem?.id === item.id) {
        selectedItem = null;
      }
      adminMessage = 'Item deleted.';
      await Promise.all([loadAllMedia(), loadMedia()]);
    } catch {
      adminError = 'Could not delete item.';
    } finally {
      adminBusy = false;
    }
  }

  function hideLogoOnError(e: Event) {
    const img = e.currentTarget as HTMLImageElement;
    if (img) img.hidden = true;
  }

  function normalizeConsoleLogoScale(e: Event) {
    const img = e.currentTarget as HTMLImageElement;
    if (!img || !img.naturalWidth || !img.naturalHeight) return;
    const ratio = img.naturalWidth / img.naturalHeight;
    // Slightly scale down medium-wide wordmarks to keep icon sizes visually even.
    const scale = ratio >= 2.3 ? 0.92 : ratio >= 1.9 ? 0.95 : ratio >= 1.5 ? 0.98 : 1;
    img.style.setProperty('--logo-optical-scale', String(scale));
  }

  function markCoverBroken(itemId: number) {
    const next = new Set(brokenCoverIds);
    next.add(itemId);
    brokenCoverIds = next;
  }

  function markSpineBroken(itemId: number) {
    const next = new Set(brokenSpineIds);
    next.add(itemId);
    brokenSpineIds = next;
  }

  function markDiscBroken(itemId: number) {
    const next = new Set(brokenDiscIds);
    next.add(itemId);
    brokenDiscIds = next;
  }

  function handleGlobalBootKeydown(event: KeyboardEvent) {
    if (event.defaultPrevented || stage !== 'boot' || bootTextVisible) return;
    if (isBootMuteKey(event)) {
      event.preventDefault();
      toggleBootMute();
      return;
    }
    if (isBootSpaceKey(event)) {
      event.preventDefault();
      unlockBootAudio();
      skipBootIntro();
    }
  }

  function handleGlobalEscapeKeydown(event: KeyboardEvent) {
    if (event.key !== 'Escape') return;
    if (navigationBlocked()) return;

    if (fetchToolsOpen) {
      event.preventDefault();
      closeFetchToolsPopup();
      return;
    }

    if (launchboxArtPickerOpen) {
      event.preventDefault();
      closeLaunchboxArtPicker();
      return;
    }

    if (confirmOpen) {
      event.preventDefault();
      closeConfirm();
      return;
    }

    if (playersDropdownOpen) {
      event.preventDefault();
      playersDropdownOpen = false;
      return;
    }

    if (starDropdownOpen) {
      event.preventDefault();
      starDropdownOpen = false;
      return;
    }

    if (librarySearchOpen && !librarySearch.trim()) {
      event.preventDefault();
      librarySearchOpen = false;
      return;
    }

    if (adminOpen) {
      event.preventDefault();
      adminOpen = false;
      return;
    }

    if (stage === 'details') {
      event.preventDefault();
      closeDetails();
      return;
    }

    if (stage !== 'boot') {
      event.preventDefault();
      backAction();
    }
  }

  onMount(() => {
    if (initialSharedItem.kind === 'none') localStorage.setItem(BOOT_VISITED_KEY, 'true');
    const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    const updateMotion = () => {
      reducedMotion = motionQuery.matches;
      if (reducedMotion && stage === 'boot') {
        bootVideoRef?.pause();
        revealBootOptions();
      }
    };
    updateMotion();
    motionQuery.addEventListener('change', updateMotion);
    const savedToken = localStorage.getItem('ps2-admin-token');
    if (savedToken) {
      adminToken = savedToken;
    }
    darkModeEnabled = localStorage.getItem(DARK_MODE_KEY) === 'true';
    loadWishlistsFromStorage();
    void refreshLocalWishlist('console');
    void refreshLocalWishlist('music');
    loadLocalStarRatingOverrides();
    history.replaceState(currentHistoryState(), '');
    window.addEventListener('popstate', handlePopState);
    window.addEventListener('keydown', handleGlobalBootKeydown);
    window.addEventListener('keydown', handleGlobalEscapeKeydown);
    window.addEventListener('storage', handleGameWishlistStorage);
    window.addEventListener('storage', handleLocalWishlistStorage);
    const retryLocalWishlistSync = () => {
      requestLocalWishlistSync('console');
      requestLocalWishlistSync('music');
    };
    window.addEventListener('online', retryLocalWishlistSync);
    const localWishlistRetryTimer = window.setInterval(retryLocalWishlistSync, 30000);
    if (initialSharedItem.kind === 'item') void loadSharedItem(initialSharedItem.token);
    else if (initialSharedItem.kind === 'none') void queueBootStart();

    if (savedToken) void loadAllMedia();
    else void loadCollectionOverview();
    void loadSystemsFromAPI();
    void loadGameWishlistFromServer().then(() => syncGameWishlistToServer());

    return () => {
      navigationTransitionId += 1;
      overviewLoadRequestId += 1;
      allMediaLoadRequestId += 1;
      overviewLoadAbort?.abort();
      allMediaLoadAbort?.abort();
      cancelMediaLoad();
      cancelSharedItemLoad();
      motionQuery.removeEventListener('change', updateMotion);
      window.removeEventListener('popstate', handlePopState);
      window.removeEventListener('keydown', handleGlobalBootKeydown);
      window.removeEventListener('keydown', handleGlobalEscapeKeydown);
      window.removeEventListener('storage', handleGameWishlistStorage);
      window.removeEventListener('storage', handleLocalWishlistStorage);
      window.removeEventListener('online', retryLocalWishlistSync);
      window.clearInterval(localWishlistRetryTimer);
      clearBootRescueTimer();
      clearBootPlaybackRetry();
      clearBootHardFailTimer();
      if (bootSoundIndicatorTimeout) {
        clearTimeout(bootSoundIndicatorTimeout);
      }
      if (bootSkipTapTimeout) {
        clearTimeout(bootSkipTapTimeout);
      }
      if (detailsInertiaFrame !== null) {
        cancelAnimationFrame(detailsInertiaFrame);
      }
      if (detailsSpinPauseTimeout) {
        clearTimeout(detailsSpinPauseTimeout);
      }
    };
  });

  function handlePopState(event: PopStateEvent) {
    const state = event.state as HistoryState | null;
    if (stage === 'library' && state?.stage !== 'library' && state?.stage !== 'details') cancelMediaLoad();
    navigationTransitionId += 1;
    cancelSharedItemLoad();
    transitionOverlay = false;
    transitionOpacity = 0;
    isTransitioning = false;
    transitionSourceStage = null;
    transitionToBlack = false;
    launchConsoleName = null;
    launchItemId = null;
    const shared = readSharedItemLink();
    if (shared.kind === 'invalid') {
      sharedItemRetryToken = null;
      sharedItemError = 'This item link is invalid.';
      return;
    }
    if (shared.kind === 'item') {
      void loadSharedItem(shared.token, state?.page ?? 0);
      return;
    } else if (!state) {
      leaveSharedItem();
      return;
    }
    if (!state) return;

    const previousStage = stage;
    const sameLibrary = stage === 'library' && state.stage === 'library'
      && category === state.category && selectedConsole === state.console;
    pageDirection = sameLibrary ? Math.sign(state.page - page) : 0;
    stage = state.stage;
    category = state.category;
    selectedConsole = state.console;
    selectedItem = state.itemId ? allMedia.find((item) => item.id === state.itemId)
      ?? media.find((item) => item.id === state.itemId) ?? null : null;
    selectedWishlistItem = null;
    selectedWishlistConsole = null;
    page = state.page;

    bootTextVisible = stage !== 'boot';

    if (stage === 'library' && !sameLibrary) {
      void loadMedia(state.category, state.console, false);
    }

    if (stage === 'boot') {
      bootStarted = false;
      bootSourceIndex = 0;
      bootVideoSource = BOOT_VIDEO_SOURCES[0] ?? BOOT_VIDEO_SRC;
      bootStartAt = previousStage === 'boot' ? 0 : BOOT_SKIP_TIME;
      bootResumeAtSix = previousStage !== 'boot';
      bootRevealAt = 9;
      bootError = false;
      bootTextVisible = false;
      void queueBootStart();
    } else {
      clearBootRescueTimer();
      clearBootPlaybackRetry();
      clearBootHardFailTimer();
    }
  }
</script>

{#snippet adminTitleField()}
  <div class="form-field admin-title-autocomplete">
    <label for="admin-item-title">Title</label>
    <input
      id="admin-item-title"
      type="text"
      bind:value={adminForm.title}
      placeholder="Title"
      required
      autocomplete="off"
      role="combobox"
      aria-autocomplete="list"
      aria-expanded={launchboxTitleSuggestionsOpen || musicAlbumSuggestionsOpen}
      aria-controls={launchboxTitleSuggestionsOpen ? 'game-title-results' : musicAlbumSuggestionsOpen ? 'music-title-results' : undefined}
      aria-activedescendant={titleSuggestionIndex >= 0 && (launchboxTitleSuggestionsOpen || musicAlbumSuggestionsOpen) ? `${launchboxTitleSuggestionsOpen ? 'game' : 'music'}-title-option-${titleSuggestionIndex}` : undefined}
      on:input={handleAdminTitleInput}
      on:keydown={handleTitleSearchKeydown}
      on:focus={handleAdminTitleFocus}
      on:blur={handleAdminTitleBlur}
    />
    {#if launchboxTitleSuggestionsBusy || musicAlbumSuggestionsBusy}<p role="status">Searching titles…</p>{/if}
    {#if titleSuggestionsError}<p role="alert">{titleSuggestionsError}</p>{/if}
    {#if launchboxTitleSuggestionsOpen && (launchboxTitleSuggestions.length > 0 || launchboxTitleSuggestionsBusy)}
      <ul id="game-title-results" class="admin-title-suggestions" role="listbox" aria-label="Game title results">
        {#if launchboxTitleSuggestionsBusy}
          <li class="admin-title-suggestion admin-title-suggestion--status">Searching LaunchBox...</li>
        {:else}
          {#each launchboxTitleSuggestions as suggestion, index}
            <li>
              <button
                type="button"
                class="admin-title-suggestion"
                class:active={titleSuggestionIndex === index}
                id={`game-title-option-${index}`}
                role="option"
                aria-selected={titleSuggestionIndex === index}
                on:click={() => selectLaunchboxTitleSuggestion(suggestion)}
              >
                <span class="admin-title-suggestion-title">{suggestion.title}</span>
                {#if suggestion.platform}
                  <span class="admin-title-suggestion-platform">{suggestion.platform}</span>
                {/if}
              </button>
            </li>
          {/each}
        {/if}
      </ul>
    {/if}
    {#if musicAlbumSuggestionsOpen && (musicAlbumSuggestions.length > 0 || musicAlbumSuggestionsBusy)}
      <ul id="music-title-results" class="admin-title-suggestions" role="listbox" aria-label="Album title results">
        {#if musicAlbumSuggestionsBusy}
          <li class="admin-title-suggestion admin-title-suggestion--status">Searching Deezer...</li>
        {:else}
          {#each musicAlbumSuggestions as suggestion, index}
            <li>
              <button
                type="button"
                class="admin-title-suggestion"
                class:active={titleSuggestionIndex === index}
                id={`music-title-option-${index}`}
                role="option"
                aria-selected={titleSuggestionIndex === index}
                on:click={() => selectMusicAlbumSuggestion(suggestion)}
              >
                <span class="admin-title-suggestion-title">{suggestion.title}</span>
                {#if suggestion.artist}
                  <span class="admin-title-suggestion-platform">{suggestion.artist}</span>
                {/if}
              </button>
            </li>
          {/each}
        {/if}
      </ul>
    {/if}
  </div>
{/snippet}

{#snippet adminLoadedArtFields()}
  {#if adminForm.category === 'Games'}
    <section class="admin-loaded-art" aria-label="Loaded Art">
      <p class="admin-loaded-art-title">Loaded Art</p>
      <div class="admin-loaded-art-grid">
        {#each [
          { field: 'cover_image' as GameArtField, inputId: 'cover-art', label: 'Box Art', empty: 'No box art loaded', choose: 'Choose box art from available sources' },
          { field: 'disc_image' as GameArtField, inputId: 'disc-art', label: 'Disc/Cart Art', empty: 'No disc/cart art loaded', choose: 'Choose disc or cart art from available sources' },
          { field: 'spine_image' as GameArtField, inputId: 'spine-art', label: 'Spine Art', empty: 'No spine art loaded', choose: 'Choose spine art from available sources' },
        ] as art}
          <div class="admin-loaded-art-item">
            <div class="admin-loaded-art-item-header">
              <span>{art.label}</span>
              <div class="admin-art-item-actions">
                <label for={`admin-upload-${art.inputId}`} class="admin-art-upload-button">Upload</label>
                <button type="button" class="admin-art-delete-button" on:click={() => clearAdminArtField(art.field)} disabled={!adminForm[art.field]}>Delete</button>
              </div>
              <input
                id={`admin-upload-${art.inputId}`}
                class="admin-art-upload-input"
                type="file"
                accept="image/*"
                on:change={(event) => handleGameArtUpload(event, art.field)}
              />
            </div>
            <div class="admin-loaded-art-media">
              <button type="button" class="admin-loaded-art-preview" class:admin-loaded-art-preview--empty={!adminForm[art.field]} on:click={() => openLaunchboxArtPicker(art.field)} aria-label={art.choose}>
                {#if adminForm[art.field]}
                  <img src={adminForm[art.field]} alt={`Fetched ${art.label.toLowerCase()}`} />
                {:else}
                  <div class="admin-loaded-art-empty">{art.empty}</div>
                {/if}
              </button>
            </div>
          </div>
        {/each}
      </div>
    </section>
  {:else}
    <section class="admin-loaded-art" aria-label="Loaded Album Art">
      <p class="admin-loaded-art-title">Loaded Art</p>
      <div class="admin-loaded-art-grid">
        <div class="admin-loaded-art-item">
          <div class="admin-loaded-art-item-header">
            <span>Album Art</span>
            <div class="admin-art-item-actions">
              <label for="admin-upload-album-art" class="admin-art-upload-button">Upload</label>
              <button type="button" class="admin-art-delete-button" on:click={() => clearAdminArtField('cover_image')} disabled={!adminForm.cover_image}>Delete</button>
            </div>
            <input id="admin-upload-album-art" class="admin-art-upload-input" type="file" accept="image/*" on:change={(event) => handleGameArtUpload(event, 'cover_image')} />
          </div>
          <div class="admin-loaded-art-media">
            <button type="button" class="admin-loaded-art-preview" class:admin-loaded-art-preview--empty={!adminForm.cover_image} on:click={() => openLaunchboxArtPicker('cover_image')} aria-label="Choose album art from Discogs and Deezer">
              {#if adminForm.cover_image}
                <img src={adminForm.cover_image} alt="Fetched album art" />
              {:else}
                <div class="admin-loaded-art-empty">No album art loaded</div>
              {/if}
            </button>
          </div>
        </div>
      </div>
    </section>
  {/if}
{/snippet}

{#snippet adminMetadataFields()}
  {#if adminForm.category === 'Games'}
    <div class="form-field">
      <label for="admin-platform">Platform</label>
      <select id="admin-platform" bind:value={adminForm.platform} on:change={handleAdminTitleInput} required>
        <option value="">Select console</option>
        {#each adminConsoleOptions as consoleName}
          <option value={consoleName}>{consoleName}</option>
        {/each}
      </select>
    </div>
    <p class="admin-step">2. Find game details, or fill them in manually</p>
    <button
      type="button"
      class="launchbox-fetch-button"
      class:pulse={canFetchLaunchBoxGameData() && !launchboxFetchBusy}
      disabled={launchboxFetchBusy}
      on:click={fetchLaunchBoxGameData}
    >
      {launchboxFetchBusy ? 'Fetching Game Data...' : 'Fetch Game Data'}
    </button>
    <div class="form-field">
      <label for="admin-launchbox-url">Manual Fetch - LaunchBox Link (Optional)</label>
      <div class="launchbox-url-fetch-row">
        <input
          id="admin-launchbox-url"
          type="url"
          bind:value={launchboxManualUrl}
          placeholder="https://gamesdb.launchbox-app.com/games/details/..."
        />
        <button
          type="button"
          class="launchbox-fetch-button"
          disabled={launchboxFetchBusy}
          on:click={fetchLaunchBoxGameDataFromUrl}
        >
          {launchboxFetchBusy ? 'Fetching...' : 'Fetch'}
        </button>
      </div>
    </div>
    {#if launchboxFetchError}
      <p class="admin-error launchbox-fetch-error">{launchboxFetchError}</p>
    {/if}
    <div class="admin-field-group">
      <label class="admin-field-label" for="admin-publishers">Publisher(s)</label>
      <div class="admin-chip-row">
        <select id="admin-publishers" bind:value={adminPublisherChoice} on:change={() => {
          if (adminPublisherChoice) {
            updateAdminSelection('publishers', adminPublisherChoice, 'add');
            adminPublisherChoice = '';
          }
        }}>
          <option value="">Select publisher</option>
          {#each adminPublisherOptions as publisherName}
            <option value={publisherName} disabled={adminForm.publishers.includes(publisherName)}>{publisherName}</option>
          {/each}
        </select>
      </div>
      {#if adminForm.publishers.length}
        <div class="admin-chip-list">
          {#each adminForm.publishers as publisherName}
            <button type="button" class="admin-chip" on:click={() => updateAdminSelection('publishers', publisherName, 'remove')}>
              {publisherName}
              <span aria-hidden="true">×</span>
            </button>
          {/each}
        </div>
      {/if}
    </div>
    <div class="admin-field-group">
      <label class="admin-field-label" for="admin-game-genres">Genre(s)</label>
      <div class="admin-chip-row">
        <select id="admin-game-genres" bind:value={adminGameGenreChoice} on:change={() => {
          if (adminGameGenreChoice) {
            updateAdminSelection('gameGenres', adminGameGenreChoice, 'add');
            adminGameGenreChoice = '';
          }
        }}>
          <option value="">Select genre</option>
          {#each adminGameGenreOptions as genreName}
            <option value={genreName} disabled={adminForm.gameGenres.includes(genreName)}>{genreName}</option>
          {/each}
        </select>
      </div>
      {#if adminForm.gameGenres.length}
        <div class="admin-chip-list">
          {#each adminForm.gameGenres as genreName}
            <button type="button" class="admin-chip" on:click={() => updateAdminSelection('gameGenres', genreName, 'remove')}>
              {genreName}
              <span aria-hidden="true">×</span>
            </button>
          {/each}
        </div>
      {/if}
    </div>
    <div class="form-field">
      <label for="admin-release-date">Release Date</label>
      <input id="admin-release-date" type="date" bind:value={adminForm.release_date} placeholder="Release date" />
    </div>
    <div class="form-field">
      <label for="admin-players">Players</label>
      <select id="admin-players" bind:value={adminForm.players}>
        <option value="">Number of players</option>
        {#each adminPlayerOptions as playerCount}
          <option value={String(playerCount)}>{playerCount}</option>
        {/each}
      </select>
    </div>
    <div class="form-field">
      <label for="admin-cooperative">Cooperative</label>
      <select id="admin-cooperative" bind:value={adminForm.cooperative}>
        {#each cooperativeOptions as cooperativeOption}
          <option value={cooperativeOption}>{cooperativeOption}</option>
        {/each}
      </select>
    </div>
    <div class="form-field">
      <label for="admin-rating">Rating</label>
      <select id="admin-rating" bind:value={adminForm.rating}>
        {#each gameRatingOptions as ratingOption}
          <option value={ratingOption}>{ratingOption}</option>
        {/each}
      </select>
    </div>
    <div class="form-field">
      <span class="star-field-label">Star Rating</span>
      <div class="star-picker" role="group" aria-label="Star rating out of 5">
        {#each [1, 2, 3, 4, 5] as n}
          <button
            type="button"
            class="star-btn"
            class:filled={adminForm.starRating !== null && n <= adminForm.starRating}
            aria-label="{n} star{n !== 1 ? 's' : ''}"
            on:click={() => { adminForm = { ...adminForm, starRating: adminForm.starRating === n ? null : n }; }}
          >★</button>
        {/each}
        {#if adminForm.starRating !== null}
          <button type="button" class="star-clear" on:click={() => { adminForm = { ...adminForm, starRating: null }; }} aria-label="Clear star rating">×</button>
        {/if}
      </div>
      <p class="star-picker-preview" aria-live="polite">
        {starDisplay(adminForm.starRating)}{adminForm.starRating !== null ? ` (${adminForm.starRating}/5)` : ''}
      </p>
    </div>
  {:else}
    <div class="form-field">
      <label for="admin-artist">Artist</label>
      <input id="admin-artist" type="text" bind:value={adminForm.artist} on:input={handleAdminTitleInput} placeholder="Artist" />
    </div>
    <p class="admin-step">2. Find the exact pressing, or enter details manually</p>
    <MusicReleasePicker
      title={adminForm.title} artist={adminForm.artist} notes={adminForm.notes}
      searchUrl={apiPath('/api/music/releases/search')} dataUrl={apiPath('/api/music/releases/data')}
      headers={mediaHeaders()} apply={applyMusicReleaseData}
    />
    <button
      type="button"
      class="launchbox-fetch-button"
      class:pulse={canFetchMusicAlbumData() && !musicFetchBusy}
      disabled={musicFetchBusy}
      on:click={() => fetchMusicAlbumData()}
    >
      {musicFetchBusy ? 'Fetching Music Data...' : 'Fetch Music Data'}
    </button>
    <p class="admin-field-hint">Optional: fetch general digital album details from Deezer. This is not a pressing lookup.</p>
    {#if musicFetchError}
      <p class="admin-error launchbox-fetch-error">{musicFetchError}</p>
    {/if}
    <div class="admin-field-group">
      <label for="admin-music-genre">Genres</label>
      <select id="admin-music-genre" bind:value={adminMusicGenreChoice} on:change={() => {
        adminForm = { ...adminForm, musicGenre: normalizeSelectionValues([...splitDelimitedValues(adminForm.musicGenre), adminMusicGenreChoice]).join(', ') };
        adminMusicGenreChoice = '';
      }}>
        <option value="">Add a genre</option>
        {#each adminMusicGenreOptions as genreName}
          <option value={genreName} disabled={splitDelimitedValues(adminForm.musicGenre).includes(genreName)}>{genreName}</option>
        {/each}
      </select>
      <div class="admin-chip-row">
        <input aria-label="Custom music genre" bind:value={adminCustomMusicGenre} placeholder="Or enter a custom genre" />
        <button type="button" on:click={() => {
          adminForm = { ...adminForm, musicGenre: normalizeSelectionValues([...splitDelimitedValues(adminForm.musicGenre), ...splitDelimitedValues(adminCustomMusicGenre)]).join(', ') };
          adminCustomMusicGenre = '';
        }}>Add genre</button>
      </div>
      {#if splitDelimitedValues(adminForm.musicGenre).length}
        <div class="admin-chip-list" aria-label="Selected music genres">
          {#each splitDelimitedValues(adminForm.musicGenre) as genreName}
            <button type="button" class="admin-chip" aria-label={`Remove genre ${genreName}`} on:click={() => {
              adminForm = { ...adminForm, musicGenre: splitDelimitedValues(adminForm.musicGenre).filter(genre => genre !== genreName).join(', ') };
            }}>{genreName} <span aria-hidden="true">×</span></button>
          {/each}
        </div>
      {/if}
    </div>
    <div class="form-field">
      <label for="admin-music-release-date">Release Date</label>
      <input id="admin-music-release-date" type="date" bind:value={adminForm.release_date} placeholder="Release date" />
    </div>
    <div class="form-field">
      <span class="star-field-label">Star Rating</span>
      <div class="star-picker" role="group" aria-label="Album star rating out of 5">
        {#each [1, 2, 3, 4, 5] as n}
          <button
            type="button"
            class="star-btn"
            class:filled={adminForm.starRating !== null && n <= adminForm.starRating}
            aria-label="{n} star{n !== 1 ? 's' : ''}"
            on:click={() => { adminForm = { ...adminForm, starRating: adminForm.starRating === n ? null : n }; }}
          >★</button>
        {/each}
        {#if adminForm.starRating !== null}
          <button type="button" class="star-clear" on:click={() => { adminForm = { ...adminForm, starRating: null }; }} aria-label="Clear star rating">×</button>
        {/if}
      </div>
      <p class="star-picker-preview" aria-live="polite">
        {starDisplay(adminForm.starRating)}{adminForm.starRating !== null ? ` (${adminForm.starRating}/5)` : ''}
      </p>
    </div>
  {/if}
  <div class="form-field">
    <label for="admin-tags">Tags (comma-separated)</label>
    <input id="admin-tags" type="text" bind:value={adminForm.tags} placeholder="Edition, color, or other details" />
  </div>
  <div class="form-field">
    <label for="admin-notes">Overview</label>
    <textarea id="admin-notes" bind:value={adminForm.notes} rows="3" placeholder="Overview"></textarea>
  </div>
{/snippet}

<svelte:window bind:innerWidth={viewportWidth} />

{#if sharedItemLoading || sharedItemError}
  <main class="shared-item-screen">
    {#if sharedItemLoading}
      <p role="status">Loading shared item...</p>
    {:else}
      <p role="alert">{sharedItemError}</p>
      {#if sharedItemRetryToken !== null}
        <button type="button" class="library-retry" on:click={() => sharedItemRetryToken !== null && loadSharedItem(sharedItemRetryToken)}>Retry</button>
      {/if}
      <button type="button" class="library-retry" on:click={leaveSharedItem}>Go to menu</button>
    {/if}
  </main>
{:else if stage === 'boot'}
  <div
    class="boot-screen"
    transition:fade={{ duration: reducedMotion ? 0 : 280, easing: cubicOut }}
    role="button"
    tabindex="0"
    aria-label={isMobile ? 'Double tap to toggle boot audio' : 'Press M to toggle boot audio'}
    on:click={handleBootScreenClick}
    on:touchend={handleBootScreenTouchEnd}
    on:keydown={(event) => {
      if (event.key.toLowerCase() === 'm') {
        event.preventDefault();
        toggleBootMute();
        return;
      }
      if (!bootTextVisible && isBootSpaceKey(event)) {
        event.preventDefault();
        skipBootIntro();
      }
    }}
  >
    <video
      bind:this={bootVideoRef}
      class="boot-video"
      class:boot-video--unavailable={bootError || reducedMotion}
      src={bootVideoSource}
      autoplay={!reducedMotion}
      preload={BOOT_VIDEO_PRELOAD}
      muted={bootMuted}
      playsinline
      on:loadedmetadata={() => {
        if (bootVideoRef) {
          bootVideoRef.setAttribute('webkit-playsinline', 'true');
          bootVideoRef.currentTime = Math.max(0, bootResumeAtSix ? BOOT_SKIP_TIME : bootStartAt);
          if (!bootResumeAtSix) {
            const duration = Number.isFinite(bootVideoRef.duration) ? bootVideoRef.duration : 9;
            bootRevealAt = Math.min(9, Math.max(1.8, duration - 0.35));
          }
        }
        if (stage === 'boot' && !bootTextVisible) {
          armBootRescueTimer();
          armBootPlaybackRetry();
        }
      }}
      on:timeupdate={() => {
        if (!bootVideoRef) return;

        if (bootVideoRef.currentTime >= BOOT_LOOP_CEILING_TIME) {
          bootVideoRef.currentTime = BOOT_SKIP_TIME;
          if (bootVideoRef.paused) {
            void bootVideoRef.play().catch(() => {
              // Keep the fallback flow alive when replaying the loop window fails.
            });
          }
        }

        if (bootResumeAtSix) {
          if (bootVideoRef.currentTime >= BOOT_SKIP_TIME) {
            revealBootOptions();
          }
        } else {
          if (bootVideoRef.currentTime >= bootRevealAt) {
            revealBootOptions();
          }
        }
      }}
      on:playing={() => {
        if (stage !== 'boot') return;
        armBootRescueTimer();
      }}
      on:waiting={() => {
        if (stage === 'boot' && !bootTextVisible) {
          armBootRescueTimer();
        }
      }}
      on:stalled={() => {
        if (stage === 'boot' && !bootTextVisible) {
          armBootRescueTimer();
        }
      }}
      on:suspend={() => {
        if (stage === 'boot' && !bootTextVisible) {
          armBootRescueTimer();
        }
      }}
      on:ended={() => {
        revealBootOptions();
      }}
      on:error={() => {
        if (tryBootVideoFailover()) return;
        revealBootOptions({ markError: true, resetStarted: true });
      }}
    >
      <track kind="captions" srclang="en" label="English" src="/ps2-intro.en.vtt" />
    </video>

    <div class="boot-vignette"></div>
    {#if transitionOverlay}
      <div class="transition-overlay" class:to-black={transitionToBlack} style="opacity: {transitionOpacity};" aria-hidden="true"></div>
    {/if}

    {#if bootSoundIndicatorVisible}
      <div class="boot-sound-indicator" transition:fade={{ duration: reducedMotion ? 0 : 260 }}>{bootSoundIndicator}</div>
    {/if}

    {#if !bootTextVisible}
      <div class="boot-skip-hint" transition:fade={{ duration: reducedMotion ? 0 : 600 }}>
        <button type="button" class="boot-skip-button" on:click|stopPropagation={skipBootIntro}>Skip intro</button>
        <div>{bootSkipHintText}</div>
        <div class="boot-mute-hint">{bootMuteHintText}</div>
      </div>
    {/if}

    {#if bootTextVisible}
      <div class="boot-brand" transition:fade={{ duration: reducedMotion ? 0 : 500 }}>
        <img src={SITE_LOGO_SRC} alt="The Avenoir Collection" class="site-brand-logo site-brand-logo--boot" draggable="false" />
      </div>
      <div class="boot-options" transition:fade={{ duration: reducedMotion ? 0 : 500 }}>
        <button type="button" class="boot-option" on:mouseenter={() => (bootHover = 'Games')} on:click={() => handleBootPick('Games')}>
          <span class="boot-option-main">Games</span>
        </button>
        <button type="button" class="boot-option" on:mouseenter={() => (bootHover = 'Music')} on:click={() => handleBootPick('Music')}>
          <span class="boot-option-main">Music</span>
        </button>
      </div>
    {/if}

    <div class="footer">
      <p class="footer-content">
        <img src={SITE_LOGO_SRC} alt="The Avenoir Collection" class="footer-brand-logo" draggable="false" />
        <span class="footer-delimiter">|</span>
        <span>&copy; 2026 ALEX PRITT</span>
      </p>
    </div>
  </div>
{:else}
  <div
    class="ps2-screen"
    class:transitioning={isTransitioning}
    class:dark-mode={darkModeEnabled && (stage === 'console' || stage === 'library' || stage === 'details')}
    transition:fade={{ duration: reducedMotion ? 0 : 280, easing: cubicOut }}
  >
    <div class="screen-fog"></div>
    {#if transitionOverlay}
      <div class="transition-overlay" class:to-black={transitionToBlack} style="opacity: {transitionOpacity};" aria-hidden="true"></div>
    {/if}

    {#if stage === 'console'}
      <section class="console-screen" transition:stageTransition>
        <div class="console-hud" class:hovering-console-header={hoveredConsole !== null}>
          <div class="library-hud-left console-header-shell">
            <img src={SITE_LOGO_SRC} alt="The Avenoir Collection" class="site-brand-logo site-brand-logo--header" draggable="false" />
            <span class="wishlist-context-copy">{wishlistToggleContextLabel}</span>
            <button
              type="button"
              class="wishlist-toggle wishlist-toggle--library wishlist-toggle--library-header"
              class:is-active={libraryView === 'wishlist'}
              on:click={toggleWishlistView}
              aria-label={wishlistIconLabel(stage, libraryView, category)}
              transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}
            >
              <span class="wishlist-toggle-toprow">
                <span class="wishlist-toggle-icon wishlist-toggle-icon--header" aria-hidden="true">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6 6.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Z M9.75 7.25h6.5v1.5h-6.5Zm0 5h6.5v1.5h-6.5Zm0 5h5v1.5h-5Z" fill="currentColor"></path>
                    <path d="M18.15 4.7c-1.04 0-1.82.64-2.16 1.28-.34-.64-1.12-1.28-2.16-1.28-1.32 0-2.38 1.02-2.38 2.31 0 2.35 4.54 4.88 4.54 4.88s4.54-2.53 4.54-4.88c0-1.29-1.06-2.31-2.38-2.31Z" fill="currentColor"></path>
                  </svg>
                  <span class="wishlist-toggle-footer wishlist-toggle-footer--under-icon">WISH LIST</span>
                </span>
                <span class="wishlist-toggle-label">{wishlistToggleContextLabel}</span>
              </span>
            </button>
          </div>
          <div class="console-toolbar" transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}>
            <button
              type="button"
              class="wishlist-toggle wishlist-toggle--library wishlist-toggle--library-toolbar filter-icon-label-host"
              data-hover-label="WISH LIST"
              class:is-active={libraryView === 'wishlist'}
              on:click={toggleWishlistView}
              aria-label={wishlistIconLabel(stage, libraryView, category)}
              transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}
            >
              <span class="wishlist-toggle-toprow">
                <span class="wishlist-toggle-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6 6.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Z M9.75 7.25h6.5v1.5h-6.5Zm0 5h6.5v1.5h-6.5Zm0 5h5v1.5h-5Z" fill="currentColor"></path>
                    <path d="M18.15 4.7c-1.04 0-1.82.64-2.16 1.28-.34-.64-1.12-1.28-2.16-1.28-1.32 0-2.38 1.02-2.38 2.31 0 2.35 4.54 4.88 4.54 4.88s4.54-2.53 4.54-4.88c0-1.29-1.06-2.31-2.38-2.31Z" fill="currentColor"></path>
                  </svg>
                </span>
                <span class="wishlist-toggle-label">{wishlistToggleContextLabel}</span>
              </span>
              <span class="wishlist-toggle-footer">WISH LIST</span>
            </button>
            <span class="toolbar-divider" aria-hidden="true">|</span>
            <button
              type="button"
              class="collection-total-icon filter-icon-label-host"
              data-hover-label={consoleOwnedGamesCostLabel}
              aria-label={consoleOwnedGamesCostLabel}
            >
              <span class="collection-total-icon-inner" aria-hidden="true">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12.04 3.2c2.57 0 4.48 1.1 5.6 2.88l-2.05 1.23c-.65-1.08-1.84-1.76-3.55-1.76-1.8 0-2.94.73-2.94 1.9 0 1.04.93 1.62 2.85 1.97l1.51.27c3.11.56 4.9 1.9 4.9 4.49 0 2.97-2.46 4.88-6.2 5.07v1.65h-2.17v-1.7c-2.76-.28-4.87-1.51-6.01-3.43l2.1-1.31c.7 1.29 2.16 2.29 4.17 2.29 2.1 0 3.44-.83 3.44-2.16 0-1.09-.88-1.75-2.82-2.11l-1.5-.27c-3.02-.55-4.93-1.9-4.93-4.39 0-2.72 2.15-4.58 5.55-4.87V3.2h2.17v1.43Z" fill="currentColor"></path>
                </svg>
              </span>
            </button>
            {#if libraryView === 'owned' && overviewLoadState === 'error'}
              <button type="button" class="console-retry" aria-label="Retry collection overview" on:click={loadCollectionOverview}>Retry</button>
            {/if}
            <span class="toolbar-divider" aria-hidden="true">|</span>
            <button
              type="button"
              class="dark-mode-toggle filter-icon-label-host"
              data-hover-label="DARK MODE"
              class:is-active={darkModeEnabled}
              on:click={toggleDarkMode}
              aria-label={darkModeToggleLabel()}
              transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}
            >
              <span class="dark-mode-toggle-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 3.4a.8.8 0 0 1 .8.8v1.65a.8.8 0 1 1-1.6 0V4.2a.8.8 0 0 1 .8-.8Zm0 14.75a.8.8 0 0 1 .8.8v1.65a.8.8 0 1 1-1.6 0V18.95a.8.8 0 0 1 .8-.8ZM5.82 6.95a.8.8 0 0 1 1.13 0l1.17 1.17a.8.8 0 1 1-1.13 1.13L5.82 8.08a.8.8 0 0 1 0-1.13Zm10.06 10.06a.8.8 0 0 1 1.13 0l1.17 1.17a.8.8 0 0 1-1.13 1.13l-1.17-1.17a.8.8 0 0 1 0-1.13ZM3.4 12a.8.8 0 0 1 .8-.8h1.65a.8.8 0 1 1 0 1.6H4.2a.8.8 0 0 1-.8-.8Zm14.75 0a.8.8 0 0 1 .8-.8h1.65a.8.8 0 1 1 0 1.6h-1.65a.8.8 0 0 1-.8-.8ZM6.95 18.18a.8.8 0 0 1 0-1.13l1.17-1.17a.8.8 0 0 1 1.13 1.13l-1.17 1.17a.8.8 0 0 1-1.13 0Zm10.06-10.06a.8.8 0 0 1 0-1.13l1.17-1.17a.8.8 0 1 1 1.13 1.13l-1.17 1.17a.8.8 0 0 1-1.13 0Z" fill="currentColor"></path>
                  <path d="M12 7.05a4.95 4.95 0 1 0 0 9.9 4.95 4.95 0 0 0 0-9.9Zm0 1.6a3.35 3.35 0 0 1 0 6.7 3.35 3.35 0 0 1 0-6.7Z" fill="currentColor"></path>
                </svg>
              </span>
            </button>
          </div>
          {#if consoleHeaderIdleVisible}
            <span
              class="console-header-inline-count console-header-copy console-header-count-copy library-header-subcopy"
              class:console-header-inline-count--visible={consoleHeaderIdleVisible}
            >
              {consoleCountCopy}
            </span>
          {/if}
          <div
            class="library-hud-right console-header-right console-header-right--console"
            class:console-header-right--active={consoleHeaderHoverVisible}
          >
            <div class="console-header-swap">
              <div class="console-header-state console-header-state--idle" class:console-header-state--visible={consoleHeaderIdleVisible}>
                <span class="console-header-copy console-header-count-copy library-header-subcopy">{consoleCountCopy}</span>
              </div>
              <div class="console-header-state console-header-state--hover" class:console-header-state--visible={consoleHeaderHoverVisible}>
                {#if consoleHeaderOption?.logoImage}
                  <img
                    src={consoleHeaderOption.logoImage}
                    alt={consoleHeaderOption.name}
                    class="console-header-logo"
                    draggable="false"
                  />
                {/if}
                <span class="console-header-copy console-header-count-copy library-header-subcopy">{hoveredConsoleCountLabel}</span>
              </div>
            </div>
          </div>
        </div>
        {#if libraryView === 'owned' && systemLoadState === 'error'}
          <div class="console-systems-alert" role="alert">
            Systems could not be loaded. The displayed list may be outdated.
            <button type="button" class="console-retry" on:click={loadSystemsFromAPI}>Retry systems</button>
          </div>
        {/if}
        <div class="console-grid">
          {#if consolePageItems.length === 0}
            <div class="library-empty-state" aria-live="polite">
              <p class="library-empty-text">{libraryView === 'wishlist' ? 'No consoles on this wish list yet.' : 'No consoles in your library yet.'}</p>
            </div>
          {/if}
          {#each consolePageItems as console, index}
            <button
              type="button"
              class="console-card"
              class:launching={launchConsoleName === console.name}
              style="--delay: {consoleDelay(index)}ms;"
              on:pointerenter={(event) => handleConsolePointerEnter(event, console.name)}
              on:mousemove={handleIconMove}
              on:pointerleave={handleConsolePointerLeave}
              on:click={() => libraryView === 'wishlist' ? openWishlistConsoleDetails(console as WishlistSystemItem) : onConsoleSelect(console.name)}
              aria-label={`Select ${console.name}`}
            >
              <span class="hover-burst"></span>
              {#if console.logoImage}
                <img
                  src={console.logoImage}
                  alt={console.name}
                  class="console-logo-img"
                  draggable="false"
                  on:load={normalizeConsoleLogoScale}
                  on:error={hideLogoOnError}
                />
              {:else}
                <span class="console-icon">{console.logo}</span>
                <span class="console-name">{console.shortName}</span>
              {/if}
              <span class="console-title">{console.name}</span>
            </button>
          {/each}
        </div>

        {#if consoleTotalPages > 1}
          <div class="pager">
            <button type="button" on:click={() => setPage(page - 1)} disabled={page === 0} aria-label="Previous page">←</button>
            <div class="pager-info">{page + 1} / {consoleTotalPages}</div>
            <button type="button" on:click={() => setPage(page + 1)} disabled={page >= consoleTotalPages - 1} aria-label="Next page">→</button>
          </div>
        {/if}
      </section>
    {/if}

    {#if stage === 'library' || stage === 'details'}
      <section class="library-screen" transition:stageTransition>
        <div class="library-hud">
          <div class="library-hud-left">
            <img src={SITE_LOGO_SRC} alt="The Avenoir Collection" class="site-brand-logo site-brand-logo--header" draggable="false" />
            <span class="wishlist-context-copy">{wishlistToggleContextLabel}</span>
            <button
              type="button"
              class="wishlist-toggle wishlist-toggle--library wishlist-toggle--library-header"
              class:is-active={libraryView === 'wishlist'}
              on:click={toggleWishlistView}
              aria-label={wishlistIconLabel(stage, libraryView, category)}
              transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}
            >
              <span class="wishlist-toggle-toprow">
                <span class="wishlist-toggle-icon wishlist-toggle-icon--header" aria-hidden="true">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6 6.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Z M9.75 7.25h6.5v1.5h-6.5Zm0 5h6.5v1.5h-6.5Zm0 5h5v1.5h-5Z" fill="currentColor"></path>
                    <path d="M18.15 4.7c-1.04 0-1.82.64-2.16 1.28-.34-.64-1.12-1.28-2.16-1.28-1.32 0-2.38 1.02-2.38 2.31 0 2.35 4.54 4.88 4.54 4.88s4.54-2.53 4.54-4.88c0-1.29-1.06-2.31-2.38-2.31Z" fill="currentColor"></path>
                  </svg>
                  <span class="wishlist-toggle-footer wishlist-toggle-footer--under-icon">WISH LIST</span>
                </span>
                <span class="wishlist-toggle-label">{wishlistToggleContextLabel}</span>
              </span>
            </button>
          </div>

          <div class="library-toolbar" class:library-toolbar--music={category === 'Music'} class:library-toolbar--search-open={librarySearchOpen} transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}>
            <button
              type="button"
              class="wishlist-toggle wishlist-toggle--library wishlist-toggle--library-toolbar filter-icon-label-host"
              data-hover-label="WISH LIST"
              class:is-active={libraryView === 'wishlist'}
              on:click={toggleWishlistView}
              aria-label={wishlistIconLabel(stage, libraryView, category)}
              transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}
            >
              <span class="wishlist-toggle-toprow">
                <span class="wishlist-toggle-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6 6.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Zm0 4.75a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5Z M9.75 7.25h6.5v1.5h-6.5Zm0 5h6.5v1.5h-6.5Zm0 5h5v1.5h-5Z" fill="currentColor"></path>
                    <path d="M18.15 4.7c-1.04 0-1.82.64-2.16 1.28-.34-.64-1.12-1.28-2.16-1.28-1.32 0-2.38 1.02-2.38 2.31 0 2.35 4.54 4.88 4.54 4.88s4.54-2.53 4.54-4.88c0-1.29-1.06-2.31-2.38-2.31Z" fill="currentColor"></path>
                  </svg>
                </span>
                <span class="wishlist-toggle-label">{wishlistToggleContextLabel}</span>
              </span>
              <span class="wishlist-toggle-footer">WISH LIST</span>
            </button>
            <span class="toolbar-divider toolbar-divider--wishlist" aria-hidden="true">|</span>
            {#if category === 'Games'}
              <div class="players-filter">
                <button
                  type="button"
                  class="players-filter-btn filter-icon-label-host"
                  data-hover-label="PLAYERS"
                  class:is-active={libraryPlayersFilter !== null}
                  on:click={() => { playersDropdownOpen = !playersDropdownOpen; starDropdownOpen = false; }}
                  aria-label="Filter by player count"
                  aria-expanded={playersDropdownOpen}
                  aria-haspopup="menu"
                >
                  <span class="players-filter-inner">
                    <img src="/controller-icon.svg" alt="" class="controller-icon" aria-hidden="true" />
                    {#if libraryPlayersFilter !== null}
                      <span class="players-filter-num">{libraryPlayersFilter}+</span>
                    {/if}
                    <span class="players-filter-caret">▾</span>
                  </span>
                </button>
                {#if playersDropdownOpen}
                  <button class="players-dropdown-backdrop" type="button" tabindex="-1" on:click={() => (playersDropdownOpen = false)} aria-label="Close player filter"></button>
                  <div class="players-dropdown" role="menu" transition:menuTransition>
                    <button
                      type="button"
                      class:selected={libraryPlayersFilter === null}
                      on:click={() => { libraryPlayersFilter = null; playersDropdownOpen = false; resetLibraryPage(); }}
                      role="menuitem"
                    >All</button>
                    {#each availablePlayerCounts as count}
                      <button
                        type="button"
                        class:selected={libraryPlayersFilter === count}
                        on:click={() => { libraryPlayersFilter = count; playersDropdownOpen = false; resetLibraryPage(); }}
                        role="menuitem"
                      >{count}+ players</button>
                    {/each}
                  </div>
                {/if}
              </div>
              <span class="toolbar-divider" aria-hidden="true">|</span>
            {/if}
            <div class="star-filter">
              <button
                type="button"
                class="star-filter-btn filter-icon-label-host"
                data-hover-label="STAR RATING"
                class:is-active={libraryStarFilter !== null}
                on:click={() => { starDropdownOpen = !starDropdownOpen; playersDropdownOpen = false; }}
                aria-label="Filter by star rating"
                aria-expanded={starDropdownOpen}
                aria-haspopup="menu"
              >
                <span class="star-filter-inner">
                  {#if libraryStarFilter !== null}
                    <span class="star-filter-num">{libraryStarFilter}+</span>
                  {/if}
                  <span class="star-filter-icon">★</span>
                  <span class="players-filter-caret">▾</span>
                </span>
              </button>
              {#if starDropdownOpen}
                <button class="players-dropdown-backdrop" type="button" tabindex="-1" on:click={() => (starDropdownOpen = false)} aria-label="Close star filter"></button>
                <div class="players-dropdown star-dropdown" role="menu" transition:menuTransition>
                  <button
                    type="button"
                    class:selected={libraryStarFilter === null}
                    on:click={() => { libraryStarFilter = null; starDropdownOpen = false; resetLibraryPage(); }}
                    role="menuitem"
                  >All Ratings</button>
                  {#each [1, 2, 3, 4, 5] as n}
                    <button
                      type="button"
                      class:selected={libraryStarFilter === n}
                      on:click={() => { libraryStarFilter = n; starDropdownOpen = false; resetLibraryPage(); }}
                      role="menuitem"
                    >{n}★+</button>
                  {/each}
                </div>
              {/if}
            </div>
            <span class="toolbar-divider" aria-hidden="true">|</span>
            <div class="library-search-shell" class:is-open={librarySearchOpen}>
              <button
                type="button"
                class="library-search-toggle filter-icon-label-host"
                data-hover-label="SEARCH"
                on:click={toggleLibrarySearch}
                aria-label="Toggle search"
                aria-expanded={librarySearchOpen}
                aria-controls="library-search"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <circle cx="11" cy="11" r="6" fill="none" stroke="currentColor" stroke-width="2"></circle>
                  <line x1="15.5" y1="15.5" x2="21" y2="21" stroke="currentColor" stroke-width="2" stroke-linecap="round"></line>
                </svg>
              </button>
              <input
                bind:this={librarySearchInput}
                id="library-search"
                type="search"
                class="library-search"
                class:is-open={librarySearchOpen}
                aria-label="Search library"
                tabindex={librarySearchOpen ? 0 : -1}
                placeholder="Search title, genre, year..."
                bind:value={librarySearch}
                on:input={resetLibraryPage}
                on:blur={collapseSearchIfEmpty}
                on:keydown={(event) => {
                  if (event.key === 'Escape') {
                    if (!librarySearch.trim()) librarySearchOpen = false;
                    playersDropdownOpen = false;
                    starDropdownOpen = false;
                  }
                }}
                autocomplete="off"
                spellcheck="false"
              />
            </div>
            <span class="toolbar-divider" aria-hidden="true">|</span>
            <button
              type="button"
              class="collection-total-icon filter-icon-label-host"
              data-hover-label={libraryCostLabel}
              aria-label={libraryCostLabel}
            >
              <span class="collection-total-icon-inner" aria-hidden="true">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12.04 3.2c2.57 0 4.48 1.1 5.6 2.88l-2.05 1.23c-.65-1.08-1.84-1.76-3.55-1.76-1.8 0-2.94.73-2.94 1.9 0 1.04.93 1.62 2.85 1.97l1.51.27c3.11.56 4.9 1.9 4.9 4.49 0 2.97-2.46 4.88-6.2 5.07v1.65h-2.17v-1.7c-2.76-.28-4.87-1.51-6.01-3.43l2.1-1.31c.7 1.29 2.16 2.29 4.17 2.29 2.1 0 3.44-.83 3.44-2.16 0-1.09-.88-1.75-2.82-2.11l-1.5-.27c-3.02-.55-4.93-1.9-4.93-4.39 0-2.72 2.15-4.58 5.55-4.87V3.2h2.17v1.43Z" fill="currentColor"></path>
                </svg>
              </span>
            </button>
            <span class="toolbar-divider" aria-hidden="true">|</span>
            <button
              type="button"
              class="dark-mode-toggle filter-icon-label-host"
              data-hover-label="DARK MODE"
              class:is-active={darkModeEnabled}
              on:click={toggleDarkMode}
              aria-label={darkModeToggleLabel()}
            >
              <span class="dark-mode-toggle-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 3.4a.8.8 0 0 1 .8.8v1.65a.8.8 0 1 1-1.6 0V4.2a.8.8 0 0 1 .8-.8Zm0 14.75a.8.8 0 0 1 .8.8v1.65a.8.8 0 1 1-1.6 0V18.95a.8.8 0 0 1 .8-.8ZM5.82 6.95a.8.8 0 0 1 1.13 0l1.17 1.17a.8.8 0 1 1-1.13 1.13L5.82 8.08a.8.8 0 0 1 0-1.13Zm10.06 10.06a.8.8 0 0 1 1.13 0l1.17 1.17a.8.8 0 0 1-1.13 1.13l-1.17-1.17a.8.8 0 0 1 0-1.13ZM3.4 12a.8.8 0 0 1 .8-.8h1.65a.8.8 0 1 1 0 1.6H4.2a.8.8 0 0 1-.8-.8Zm14.75 0a.8.8 0 0 1 .8-.8h1.65a.8.8 0 1 1 0 1.6h-1.65a.8.8 0 0 1-.8-.8ZM6.95 18.18a.8.8 0 0 1 0-1.13l1.17-1.17a.8.8 0 0 1 1.13 1.13l-1.17 1.17a.8.8 0 0 1-1.13 0Zm10.06-10.06a.8.8 0 0 1 0-1.13l1.17-1.17a.8.8 0 1 1 1.13 1.13l-1.17 1.17a.8.8 0 0 1-1.13 0Z" fill="currentColor"></path>
                  <path d="M12 7.05a4.95 4.95 0 1 0 0 9.9 4.95 4.95 0 0 0 0-9.9Zm0 1.6a3.35 3.35 0 0 1 0 6.7 3.35 3.35 0 0 1 0-6.7Z" fill="currentColor"></path>
                </svg>
              </span>
            </button>
          </div>
          {#if category === 'Games' && selectedLibraryConsole?.logoImage}
            <div class="library-hud-right console-header-right">
              <div class="console-hover-meta">
                <img src={selectedLibraryConsole.logoImage} alt={selectedLibraryConsole.name} class="console-header-logo" draggable="false" />
                {#key `${selectedLibraryConsole.name}-${libraryCountCopy}`}
                  <span class="console-header-copy console-header-count-copy library-header-subcopy">{libraryCountCopy}</span>
                {/key}
              </div>
            </div>
          {:else if libraryHeaderRight}
            <div class="library-hud-right console-header-right console-header-right--text-only">
              <span class="console-header-copy console-header-count-copy library-header-subcopy">{libraryCountCopy}</span>
            </div>
          {/if}
        </div>

        <div class="library-grid" use:libraryPagination style="--page-direction: {pageDirection};">
          {#key libraryGridKey}
            {#if libraryLoadError}
              <div class="library-empty-state">
                <p class="library-empty-text" role="alert">{libraryLoadError}</p>
                <button type="button" class="library-retry" on:click={() => loadMedia()}>Retry</button>
              </div>
            {:else if libraryLoading || visiblePageLoading || (libraryView === 'owned' && desiredPageKey !== visiblePageKey)}
              <div class="library-empty-state" role="status">
                <p class="library-empty-text">Loading library...</p>
              </div>
            {:else if filteredMedia.length === 0}
              <div class="library-empty-state" aria-live="polite">
                <div class="memory-card-wrap" aria-hidden="true">
                  <img src="/memory-card-logo.svg" alt="" class="memory-card-logo" draggable="false" />
                  <span class="memory-card-question">?</span>
                </div>
                {#if libraryHasFilters}
                  <p class="library-empty-text">No titles match your search or filters.</p>
                  <button type="button" class="library-retry" on:click={() => {
                    librarySearch = '';
                    libraryPlayersFilter = null;
                    libraryStarFilter = null;
                    resetLibraryPage();
                  }}>Clear search and filters</button>
                {:else if category === 'Games'}
                  <p class="library-empty-text">{libraryView === 'wishlist' ? 'No games on this wish list yet...' : 'No games found on memory card...'}</p>
                {:else}
                  <p class="library-empty-text">{libraryView === 'wishlist' ? 'No albums on this wish list yet.' : 'No albums in your library yet.'}</p>
                {/if}
              </div>
            {:else}
              {#each displayedMedia as item, index}
                <button
                  type="button"
                  class="library-card"
                  class:launching={launchItemId === item.id}
                  class:library-card--game={item.category === 'Games'}
                  class:library-card--music={item.category === 'Music'}
                  style="--delay: {itemDelay(index)}ms;"
                  on:mouseenter={() => (hoveredItemId = item.id)}
                  on:mousemove={handleIconMove}
                  on:mouseleave={(event) => {
                    hoveredItemId = null;
                    clearIconFollow(event);
                  }}
                  on:click={() => openItem(item)}
                  aria-label={`Open ${item.title}`}
                >
                  <span class="hover-burst"></span>
                  {#if item.category === 'Music'}
                    <span class="vinyl-wrap" aria-hidden="true">
                      <span class="vinyl-record"></span>
                      <span class="vinyl-sleeve">
                        {#if item.cover_image && !brokenCoverIds.has(item.id)}
                          <img src={item.cover_image} alt={item.title} class="library-art" loading="lazy" on:error={() => markCoverBroken(item.id)} />
                        {:else}
                          <span class="library-fallback">{iconInitials(item.title)}</span>
                        {/if}
                      </span>
                    </span>
                  {:else}
                    <span
                      class={`disc-case${caseGeometryClass(item.platform)}`}
                      aria-hidden="true"
                    >
                      <span class="disc-case-spine">
                        {#if item.spine_image && !brokenSpineIds.has(item.id)}
                          <img src={item.spine_image} alt="" class="spine-image spine-image--bg" aria-hidden="true" draggable="false" />
                          <img src={item.spine_image} alt="" class="spine-image spine-image--fg" aria-hidden="true" draggable="false" on:error={() => markSpineBroken(item.id)} />
                        {/if}
                      </span>
                      <span class="disc-case-front">
                        {#if item.cover_image && !brokenCoverIds.has(item.id)}
                          <img src={item.cover_image} alt="" class="library-art library-art--bg" loading="lazy" aria-hidden="true" />
                          <img src={item.cover_image} alt={item.title} class="library-art library-art--fg" loading="lazy" on:error={() => markCoverBroken(item.id)} />
                        {:else}
                          <span class="library-fallback">{iconInitials(item.title)}</span>
                        {/if}
                      </span>
                      <span class={`disc-case-disc ${discBackingClass(item)}${isCartridgePlatform(item.platform) ? ' disc-case-disc--cartridge' : ''}`}>
                        {#if item.disc_image && !brokenDiscIds.has(item.id)}
                          <img src={item.disc_image} alt="" class={`disc-image${isCartridgePlatform(item.platform) ? ' disc-image--cartridge' : ''}`} aria-hidden="true" draggable="false" on:error={() => markDiscBroken(item.id)} />
                        {:else if isCartridgePlatform(item.platform) && item.cover_image && !brokenCoverIds.has(item.id)}
                          <img src={item.cover_image} alt="" class="disc-image disc-image--cartridge" aria-hidden="true" draggable="false" on:error={() => markCoverBroken(item.id)} />
                        {:else}
                          <span class="disc-shell-fallback">{iconInitials(item.title)}</span>
                        {/if}
                        {#if !isCartridgePlatform(item.platform)}
                          <span class="disc-hole"></span>
                        {/if}
                      </span>
                    </span>
                  {/if}
                  <span class="library-title">{item.title}</span>
                  {#if isWishlistMediaItem(item) && targetReached(item)}
                    <span class="library-target-badge">At your price</span>
                  {/if}
                </button>
              {/each}
            {/if}
          {/key}
        </div>

        {#if filteredTotalPages > 1}
          <div class="pager">
            <button type="button" on:click={() => setPage(page - 1)} disabled={page === 0} aria-label="Previous page">←</button>
            <div class="pager-info" aria-live="polite">{page + 1} / {filteredTotalPages}</div>
            <button type="button" on:click={() => setPage(page + 1)} disabled={page >= filteredTotalPages - 1} aria-label="Next page">→</button>
          </div>
          <p class="pagination-hint">Drag or swipe to turn the page</p>
        {/if}
      </section>
    {/if}

    {#if stage === 'details' && detailItem}
      <button
        type="button"
        class="details-overlay"
        aria-label="Close details"
        on:click={closeDetails}
        transition:popupOverlayTransition
      ></button>
      <section class="details-screen" class:dark-mode={darkModeEnabled} transition:popupPanelTransition>
        <button type="button" class="popup-close details-close" aria-label="Close details" on:click={closeDetails}>×</button>
        {#if detailsConsoleLogo}
          <img src={detailsConsoleLogo} alt="" class="details-console-logo-bg" aria-hidden="true" draggable="false" />
        {/if}
        <div class="details-left">
          <div class="details-rotator-control" style="--details-manual-ry: {detailsManualRotateY}deg;">
            <button
              type="button"
              class="details-rotator"
              class:spin-paused={detailsSpinPaused || detailsDragActive}
              aria-label="Rotate selected icon"
              on:dragstart|preventDefault
              on:pointerdown={beginDetailsRotate}
              on:pointermove={trackDetailsRotate}
              on:pointerup={endDetailsRotate}
              on:pointercancel={endDetailsRotate}
              on:keydown={(event) => {
                if (event.key === 'ArrowLeft') {
                  event.preventDefault();
                  detailsSpinPaused = true;
                  detailsManualRotateY -= 12;
                  scheduleDetailsSpinResume();
                } else if (event.key === 'ArrowRight') {
                  event.preventDefault();
                  detailsSpinPaused = true;
                  detailsManualRotateY += 12;
                  scheduleDetailsSpinResume();
                }
              }}
            >
              {#if detailItem.category === 'Games'}
                {#if isCartridgePlatform(detailItem.platform)}
                  <div class="details-cart-flipper">
                    <div class="details-disc-flip-face details-disc-flip-face--front">
                      <div class={`details-cartridge ${discBackingClass(detailItem)}`}>
                        <span class="disc-shell-backing"></span>
                        {#if detailItem.disc_image && !brokenDiscIds.has(detailItem.id)}
                          <img src={detailItem.disc_image} alt={detailItem.title} class="details-cartridge-art" draggable="false" on:error={() => markDiscBroken(detailItem.id)} />
                        {:else if detailItem.cover_image && !brokenCoverIds.has(detailItem.id)}
                          <img src={detailItem.cover_image} alt={detailItem.title} class="details-cartridge-art" draggable="false" on:error={() => markCoverBroken(detailItem.id)} />
                        {:else}
                          <div class="details-cartridge-fallback">{iconInitials(detailItem.title)}</div>
                        {/if}
                      </div>
                    </div>
                    <div class="details-disc-flip-face details-disc-flip-face--back" aria-hidden="true">
                      <div class={`details-cartridge details-cartridge--back ${discBackingClass(detailItem)}`}>
                        <span class="disc-shell-backing"></span>
                        <span class="details-cartridge-back-panel"></span>
                        <span class="details-cartridge-contacts"></span>
                      </div>
                    </div>
                  </div>
                {:else}
                  <div class="details-disc-flipper">
                    <div class="details-disc-flip-face details-disc-flip-face--front">
                      <div class={`details-game-disc ${discBackingClass(detailItem)}`}>
                        <span class="disc-shell-backing"></span>
                        {#if detailItem.disc_image && !brokenDiscIds.has(detailItem.id)}
                          <img src={detailItem.disc_image} alt={detailItem.title} class="details-game-disc-art" draggable="false" on:error={() => markDiscBroken(detailItem.id)} />
                        {:else}
                          <div class="details-game-disc-fallback">{iconInitials(detailItem.title)}</div>
                        {/if}
                        <span class="disc-hole"></span>
                        <span class="details-game-disc-shine"></span>
                      </div>
                    </div>
                    <div class="details-disc-flip-face details-disc-flip-face--back" aria-hidden="true">
                      <div class={`details-game-disc ${discBackingClass(detailItem)}`}>
                        <span class="disc-shell-backing"></span>
                        <span class="disc-hole"></span>
                      </div>
                    </div>
                  </div>
                {/if}
              {:else}
                <span class="vinyl-wrap details-vinyl" aria-hidden="true">
                  <span class="vinyl-record"></span>
                  <span class="vinyl-sleeve">
                    {#if detailItem.cover_image}
                      <img src={detailItem.cover_image} alt={detailItem.title} class="library-art" draggable="false" />
                    {:else}
                      <span class="library-fallback">{iconInitials(detailItem.title)}</span>
                    {/if}
                  </span>
                </span>
              {/if}
            </button>
          </div>
        </div>

        <div class="details-right">
          <p class="details-line-2">{detailItem.title}</p>
          <div class="details-tags" aria-label="Details tags">
            {#each detailTags(detailItem) as tag}
              <button
                type="button"
                class={`details-tag details-tag--${tag.tone}`}
                on:click={() => applyDetailTagFilter(tag.query)}
              >
                {tag.label}
              </button>
            {/each}
          </div>
          {#if detailItem.category === 'Games' || detailItem.category === 'Music'}
            <div class="details-star-ratings" aria-label="Star rating">
              <div class="details-star-row">
                <span class="details-star-label">MY RATING</span>
                {#if isAdmin}
                  <div class="details-star-picker" role="group" aria-label="Set star rating">
                    {#each [1, 2, 3, 4, 5] as n}
                      <button
                        type="button"
                        class="star-btn details-star-btn"
                        class:filled={detailEditedStarRating !== null && n <= detailEditedStarRating}
                        aria-label="{n} star{n !== 1 ? 's' : ''}"
                        on:click={() => setDetailStarRating(n)}
                      >★</button>
                    {/each}
                  </div>
                {:else}
                  <span class="details-stars details-stars--readonly" aria-label={detailEditedStarRating != null ? `${detailEditedStarRating} out of 5 stars` : 'No star rating assigned'}>
                    {starDisplay(detailEditedStarRating)}
                  </span>
                {/if}
                {#if detailRatingMessage}
                  <span class="details-rating-message">{detailRatingMessage}</span>
                {/if}
              </div>
            </div>
          {/if}
          <p class="details-line-5">{detailItem.notes?.trim() || 'No description available.'}</p>

          <section class="details-price" aria-label="Price details" class:details-price--expanded={detailPriceExpanded}>
            <div class="details-price-header">
              <div class="details-price-header-main">
                <h3 class="details-price-title">PRICE</h3>
                <div class="details-price-summary" aria-label="Price summary">
                  {#each detailPriceData.entries as entry, index}
                    {#if index > 0}
                      <span class="details-price-summary-divider" aria-hidden="true"></span>
                    {/if}
                    <button type="button" class="details-price-summary-chip" class:is-owned={entry.owned} on:click={() => openPriceSource(entry.url)} disabled={!entry.url}>
                      <span class="details-price-summary-label">{entry.label}{#if entry.owned}<span class="visually-hidden"> (your copy)</span>{/if}</span>
                      <span class="details-price-summary-value price-color--{entry.edition}">{formatPrice(entry.value)}</span>
                    </button>
                  {/each}
                </div>
              </div>
              <button
                type="button"
                class="details-price-toggle"
                aria-expanded={detailPriceExpanded}
                aria-label={detailPriceExpanded ? 'Collapse price details' : 'Expand price details'}
                on:click={() => (detailPriceExpanded = !detailPriceExpanded)}
              ><span class="details-price-toggle-icon" class:is-expanded={detailPriceExpanded}>▼</span></button>
            </div>

            {#if priceFetches(detailItem.price_data_json, detailItem.price_last_fetched_at).length}
              <p class="details-price-fetched">
                {#each priceFetches(detailItem.price_data_json, detailItem.price_last_fetched_at) as fetched}
                  <span class:is-out-of-date={fetched.outOfDate}>{fetched.label} prices fetched {formatFetchDate(fetched.at)}{fetched.outOfDate ? ' · may be out of date' : ''}</span>
                {/each}
                {#if discogsPageUrl(detailItem.price_data_json)}
                  <span><a href={discogsPageUrl(detailItem.price_data_json)} target="_blank" rel="noopener">Data provided by Discogs.</a></span>
                {/if}
              </p>
            {/if}
            {#if detailIsWishlist && targetPrice(parsePriceData(detailItem.price_data_json)) !== null}
              <p class="details-price-target" class:is-reached={targetReached(detailItem)}>
                Target {formatPrice(targetPrice(parsePriceData(detailItem.price_data_json)))}{targetReached(detailItem) ? ' · At or below your target' : ''}
              </p>
            {/if}

            {#if detailPriceExpanded}
              <div class="details-price-body">
                <div class="details-price-row">
                  <div class="details-price-metric">
                    <p class="details-price-metric-label">YOUR COPY</p>
                    {#if detailPriceData.owned}
                      <p class="details-price-range price-color--{detailPriceData.owned.edition}">{formatPrice(detailPriceData.owned.value)}</p>
                      <p class="details-price-owned-edition">{editionLabel(detailItem.category, detailPriceData.owned.edition)}</p>
                      <p class="details-price-last-fetch">{priceSourceNote(detailPriceData.owned, detailPriceData)}</p>
                    {/if}
                  </div>

                  <div class="details-price-divider" aria-hidden="true"></div>

                  <div class="details-price-metric">
                    <p class="details-price-metric-label">{detailPriceData.source === 'ebay'
                      ? (detailPriceData.basis === 'sold' ? 'EBAY SOLD' : 'EBAY ASKING')
                      : detailItem.category === 'Games' ? 'GUIDE VALUE' : 'ASKING PRICE ESTIMATE'}</p>
                    <div class="details-price-conditions">
                      {#each detailPriceData.entries as entry}
                        <button type="button" class="price-chip price-chip--{entry.edition}" class:is-owned={entry.owned} disabled={!entry.url} on:click={() => openPriceSource(entry.url)}>
                          <span class="price-chip-value">{formatPrice(entry.value)}</span>
                          <span class="price-chip-label">{entry.label}{entry.manual ? ' *' : ''}</span>
                        </button>
                      {/each}
                    </div>
                    {#if detailPriceData.entries.some((entry) => entry.manual)}
                      <p class="details-price-last-fetch">* Entered by hand</p>
                    {/if}
                  </div>

                  <div class="details-price-divider" aria-hidden="true"></div>

                  <div class="details-price-metric">
                    <p class="details-price-metric-label">CONDITION PREMIUM</p>
                    <p class="details-price-last-fetch">Compared with {detailItem.category === 'Games' ? 'loose' : 'standard'}; not historical price movement.</p>
                    <div class="details-price-change-list">
                      {#each detailPriceData.entries.slice(1) as entry, index}
                        {#if index > 0}
                          <span class="details-price-change-divider" aria-hidden="true"></span>
                        {/if}
                        <div class="details-price-change-row">
                          <span class="details-price-change-row-label price-color--{entry.edition}">{entry.label}</span>
                          <span
                            class="details-price-change-row-value"
                            class:is-up={entry.premium !== null && entry.premium >= 0}
                            class:is-down={entry.premium !== null && entry.premium < 0}
                          >{entry.premium === null ? '—' : formatPercentChange(entry.premium)}</span>
                        </div>
                      {/each}
                    </div>
                  </div>
                </div>

                <p class="details-price-links">
                  <a href={priceSearchUrl(detailItem.category, detailItem.title, detailItem.category === 'Games' ? detailItem.platform : detailItem.artist)} target="_blank" rel="noopener noreferrer">
                    Look up on {detailItem.category === 'Games' ? 'PriceCharting' : 'Discogs'} ↗
                  </a>
                </p>

                <PriceHistoryPanel
                  subject={detailIsWishlist && selectedWishlistItem ? `wishlist:${selectedWishlistItem.wishlistId}` : `media:${detailItem.id}`}
                  category={detailItem.category === 'Music' ? 'Music' : 'Games'}
                  title={detailItem.title}
                  owner={(detailItem.category === 'Games' ? detailItem.platform : detailItem.artist) ?? ''}
                  priceDataJson={detailItem.price_data_json}
                  ownedEdition={detailPriceData.owned?.edition ?? null}
                  fetchedAt={detailItem.price_last_fetched_at}
                  {apiPath}
                  token={adminToken}
                  {isAdmin}
                  onSaveData={saveDetailPriceData}
                  onRefresh={fetchDetailPriceData}
                />

                {#if isAdmin}
                  <div class="details-price-admin">
                    <button
                      type="button"
                      class="details-price-fetch details-price-action"
                      on:click={fetchDetailPriceData}
                      disabled={detailPriceFetchBusy}
                    >{detailPriceFetchBusy ? 'Fetching...' : 'Fetch Price Data'}</button>
                    <button
                      type="button"
                      class="details-price-alternatives details-price-action"
                      on:click={openPriceAlternatives}
                      disabled={priceAlternativesBusy || detailPriceFetchBusy}
                    >{priceAlternativesBusy ? 'Searching...' : 'Show Alternatives'}</button>
                    <p class="details-price-last-fetch">LAST PRICE DATA FETCH: {formatFetchDate(detailItem.price_last_fetched_at)}</p>
                  </div>

                  {#if priceAlternativesOpen}
                    <div class="details-price-alternatives-panel">
                      <div class="details-price-alternatives-header">
                        <span>Pricing Alternatives</span>
                        <button type="button" class="details-price-alternatives-close" on:click={closePriceAlternatives} aria-label="Close alternatives">×</button>
                      </div>
                      <label for="manual-price-source">{priceAlternativesKind === 'game' ? 'Public PriceCharting product URL' : 'Discogs release ID or URL'}</label>
                      <input id="manual-price-source" type="text" bind:value={manualPriceSource} />
                      <button type="button" disabled={detailPriceFetchBusy || !manualPriceSource.trim()} on:click={applyManualPriceSource}>Use exact pricing source</button>
                      <p class="details-price-last-fetch">{priceAlternativesKind === 'game'
                        ? 'PriceCharting often blocks automated requests. If this fails, open the item there and type the prices under Edit.'
                        : 'Discogs requires a backend token. Asking prices are not verified sale prices.'} The source you pick is remembered for this item.</p>
                      {#if priceAlternativesError}
                        <p class="details-price-alternatives-error">{priceAlternativesError}</p>
                      {:else if !priceAlternativesBusy && priceAlternatives.length === 0}
                        <p class="details-price-alternatives-error">No alternatives found.</p>
                      {/if}
                      <ul class="details-price-alternatives-list">
                        {#each priceAlternatives as candidate}
                          <li>
                            <button
                              type="button"
                              class="details-price-alternative-option"
                              on:click={() => applyPriceAlternative(candidate)}
                              disabled={detailPriceFetchBusy}
                            >
                              <span class="details-price-alternative-title">
                                {candidate.title}
                                {#if priceAlternativesKind === 'game' && candidate.platform}
                                  <span class="details-price-alternative-sub">({candidate.platform})</span>
                                {/if}
                                {#if priceAlternativesKind === 'music' && candidate.year}
                                  <span class="details-price-alternative-sub">({candidate.year}{candidate.is_limited ? ', Limited' : ''})</span>
                                {/if}
                              </span>
                              <span class="details-price-alternative-value">
                                {#if priceAlternativesKind === 'game'}
                                  {formatPrice(candidate.average?.loose?.value)} / {formatPrice(candidate.average?.cib?.value)} / {formatPrice(candidate.average?.new?.value)}
                                {:else}
                                  {formatPrice(candidate.lowest_price)}
                                {/if}
                              </span>
                            </button>
                          </li>
                        {/each}
                      </ul>
                    </div>
                  {/if}
                {/if}

                {#if detailPriceFetchStatus || detailPriceFetchError || detailPriceFetchBusy}
                  <div class="details-price-fetch-state" class:has-error={Boolean(detailPriceFetchError)} aria-live="polite">
                    <p class="details-price-fetch-state-text">{detailPriceFetchError || detailPriceFetchStatus}</p>
                    <div class="details-progress-track" aria-hidden="true">
                      <span class="details-progress-fill" style={`width: ${Math.max(0, Math.min(100, detailPriceFetchProgress))}%;`}></span>
                    </div>
                  </div>
                {/if}
              </div>
            {/if}
          </section>

          <div class="details-actions">
            <div class="details-actions-right">
              {#if !detailIsWishlist}
                <button type="button" class="details-save-rating" on:click={() => copyItemLink(detailItem)}>Copy link</button>
                {#if shareLinkMessage}<span class="details-rating-message" role="status">{shareLinkMessage}</span>{/if}
              {/if}
              {#if detailRatingDirty}
                <button
                  type="button"
                  class="details-save-rating"
                  on:click={saveDetailRatingChanges}
                  disabled={detailRatingSaving || (detailIsWishlist && adminBusy)}
                  transition:fade={{ duration: reducedMotion ? 0 : 240 }}
                >{detailRatingSaving ? 'Saving...' : 'Save Changes'}</button>
              {/if}
              {#if isAdmin}
                <div class="details-admin-actions">
                  {#if detailIsWishlist && selectedWishlistItem}
                    <button type="button" disabled={adminBusy || bulkAddWishlistBusy || completedWishlistTransfers.has(`${selectedWishlistItem.wishlistKind}:${selectedWishlistItem.wishlistId}`)} on:click={() => selectedWishlistItem && addWishlistMediaToLibrary(selectedWishlistItem)}>Add to Library</button>
                    <button type="button" disabled={adminBusy} on:click={() => selectedWishlistItem && startEditWishlistMedia(selectedWishlistItem)}>Edit</button>
                    <button type="button" class="danger" disabled={adminBusy} on:click={() => selectedWishlistItem && deleteWishlistSelection(selectedWishlistItem.wishlistKind, selectedWishlistItem.wishlistId, selectedWishlistItem)}>Delete</button>
                  {:else}
                    <button type="button" on:click={() => openEditConfirm(detailItem, true)}>Edit</button>
                    <button type="button" class="danger" on:click={() => openDeleteConfirm(detailItem)}>Delete</button>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
          {#if selectedWishlistItem && wishlistTransferError?.kind === selectedWishlistItem.wishlistKind && wishlistTransferError.wishlistId === selectedWishlistItem.wishlistId}
            <p class="admin-error" role="alert">{wishlistTransferError.message}</p>
          {:else if isAdmin && selectedWishlistItem && completedWishlistTransfers.has(`${selectedWishlistItem.wishlistKind}:${selectedWishlistItem.wishlistId}`)}
            <p class="admin-error" role="status">Already added in this tab. Review the library before retrying.</p>
          {/if}
        </div>
      </section>
    {/if}

    {#if stage === 'console' && selectedWishlistConsole}
      <button
        type="button"
        class="details-overlay"
        aria-label="Close console details"
        on:click={closeWishlistConsoleDetails}
        transition:popupOverlayTransition
      ></button>
      <section class="details-screen details-screen--console-wishlist" class:dark-mode={darkModeEnabled} transition:popupPanelTransition>
        <button type="button" class="popup-close details-close" aria-label="Close console details" on:click={closeWishlistConsoleDetails}>×</button>
        <div class="details-left details-left--console-wishlist">
          <div class="systems-logo-container systems-logo-container--detail">
            {#if selectedWishlistConsole.logoImage}
              <img src={selectedWishlistConsole.logoImage} alt={selectedWishlistConsole.name} class="systems-logo" draggable="false" />
            {:else}
              <span class="systems-fallback">{selectedWishlistConsole.shortName}</span>
            {/if}
          </div>
        </div>
        <div class="details-right">
          <p class="details-line-2">{selectedWishlistConsole.name}</p>
          <p class="details-line-5">{selectedWishlistConsole.caseType ? `${selectedWishlistConsole.caseType[0].toUpperCase()}${selectedWishlistConsole.caseType.slice(1)} system` : 'Wish list console'}</p>
          <div class="details-actions">
            {#if isAdmin}
              <div class="details-admin-actions">
                <button type="button" disabled={adminBusy || bulkAddWishlistBusy || completedWishlistTransfers.has(`console:${selectedWishlistConsole.wishlistId}`)} on:click={() => selectedWishlistConsole && addWishlistConsoleToLibrary(selectedWishlistConsole)}>Add to Library</button>
                <button type="button" disabled={adminBusy} on:click={() => selectedWishlistConsole && startEditWishlistConsole(selectedWishlistConsole)}>Edit</button>
                <button type="button" class="danger" disabled={adminBusy} on:click={() => selectedWishlistConsole && deleteWishlistSelection('console', selectedWishlistConsole.wishlistId, selectedWishlistConsole)}>Delete</button>
              </div>
            {/if}
          </div>
          {#if wishlistTransferError?.kind === 'console' && wishlistTransferError.wishlistId === selectedWishlistConsole.wishlistId}
            <p class="admin-error" role="alert">{wishlistTransferError.message}</p>
          {:else if isAdmin && completedWishlistTransfers.has(`console:${selectedWishlistConsole.wishlistId}`)}
            <p class="admin-error" role="status">Already added in this tab. Review the library before retrying.</p>
          {/if}
        </div>
      </section>
    {/if}

    {#if launchboxArtPickerOpen}
      <div class="launchbox-art-picker-overlay" role="dialog" aria-modal="true" aria-labelledby="launchbox-art-picker-title" tabindex="-1" use:modalFocus transition:popupOverlayTransition>
        <button type="button" class="launchbox-art-picker-backdrop" tabindex="-1" aria-hidden="true" aria-label="Close art selector" on:click={closeLaunchboxArtPicker}></button>
        <div class="launchbox-art-picker-panel" transition:popupPanelTransition>
          <button type="button" class="popup-close" aria-label="Close art selector" on:click={closeLaunchboxArtPicker}>×</button>
          <div class="launchbox-art-picker-header">
            <h3 id="launchbox-art-picker-title">Choose {adminArtPickerLabel(launchboxArtPickerField ?? 'cover_image')}</h3>
          </div>
          {#if launchboxArtPickerBusy}
            <p class="launchbox-art-picker-state">Loading art options from available sources...</p>
          {:else if launchboxArtPickerError}
            <p class="admin-error launchbox-art-picker-state">{launchboxArtPickerError}</p>
          {:else if launchboxArtPickerSource === 'music' && (launchboxArtOptionsBySource.discogs.length || launchboxArtOptionsBySource.deezer.length)}
            {#if launchboxArtPickerStatus}
              <p class="launchbox-art-picker-state">{launchboxArtPickerStatus}</p>
            {/if}

            {#if launchboxArtOptionsBySource.discogs.length}
              <section class="launchbox-art-picker-source-section" aria-label="Discogs results">
                <h4 class="launchbox-art-picker-source-title">Discogs</h4>
                <div class="launchbox-art-picker-grid">
                  {#each launchboxArtOptionsBySource.discogs as artOption, index}
                    <button
                      type="button"
                      class="launchbox-art-picker-option"
                      on:click={() => chooseLaunchboxArtOption(artOption)}
                      aria-label={`Select Discogs ${adminArtPickerLabel(launchboxArtPickerField ?? 'cover_image')} option ${index + 1}`}
                    >
                      <img src={artOption} alt={`Discogs art option ${index + 1}`} loading="lazy" />
                    </button>
                  {/each}
                </div>
              </section>
            {/if}

            {#if launchboxArtOptionsBySource.deezer.length}
              <section class="launchbox-art-picker-source-section" aria-label="Deezer results">
                <h4 class="launchbox-art-picker-source-title">Deezer</h4>
                <div class="launchbox-art-picker-grid">
                  {#each launchboxArtOptionsBySource.deezer as artOption, index}
                    <button
                      type="button"
                      class="launchbox-art-picker-option"
                      on:click={() => chooseLaunchboxArtOption(artOption)}
                      aria-label={`Select Deezer ${adminArtPickerLabel(launchboxArtPickerField ?? 'cover_image')} option ${index + 1}`}
                    >
                      <img src={artOption} alt={`Deezer art option ${index + 1}`} loading="lazy" />
                    </button>
                  {/each}
                </div>
              </section>
            {/if}
          {:else if launchboxArtOptions.length}
            {#if launchboxArtPickerStatus}
              <p class="launchbox-art-picker-state">{launchboxArtPickerStatus}</p>
            {/if}
            <div class="launchbox-art-picker-grid">
              {#each launchboxArtOptions as artOption, index}
                <button
                  type="button"
                  class="launchbox-art-picker-option"
                  on:click={() => chooseLaunchboxArtOption(artOption)}
                  aria-label={`Select ${adminArtPickerLabel(launchboxArtPickerField ?? 'cover_image')} option ${index + 1}`}
                >
                  <img src={artOption} alt={`Art option ${index + 1}`} loading="lazy" />
                </button>
              {/each}
            </div>
          {:else}
            <p class="launchbox-art-picker-state">No options available.</p>
          {/if}
        </div>
      </div>
    {/if}

    {#if confirmOpen && (confirmItem || confirmSystem)}
      <div class="confirm-overlay" role="dialog" aria-modal="true" aria-labelledby="confirm-title" tabindex="-1" use:modalFocus transition:popupOverlayTransition>
        <button type="button" class="confirm-backdrop" tabindex="-1" aria-hidden="true" aria-label="Close confirmation" on:click={closeConfirm}></button>
        <div class="confirm-panel" transition:popupPanelTransition>
          <button type="button" class="popup-close" aria-label="Close confirmation" on:click={closeConfirm}>×</button>
          <h3 id="confirm-title">{confirmMode === 'delete-system' ? 'Delete System?' : confirmMode === 'delete' ? 'Delete Item?' : 'Edit Item?'}</h3>
          <p>
            {#if confirmMode === 'delete-system'}
              Delete "{confirmSystem?.name}" from the system manager? Its games and wish-list entries will remain stored but won't appear in the console view until a system with the same name is added again. The system's customizations won't be restored.
            {:else if confirmItem}
              {#if confirmMode === 'delete'}
                Delete "{confirmItem.title}" from the library? This cannot be undone.
              {:else}
                Open "{confirmItem.title}" in the editor?
              {/if}
            {/if}
          </p>
          <div class="confirm-actions">
            <button type="button" class="ghost" on:click={closeConfirm}>Cancel</button>
            <button type="button" class:danger={confirmMode !== 'edit'} on:click={confirmAction}>
              {confirmMode === 'edit' ? 'Edit' : 'Delete'}
            </button>
          </div>
        </div>
      </div>
    {/if}

    {#if stage !== 'details'}
      <button type="button" class="back-button" on:click={backAction} transition:fade={{ duration: reducedMotion ? 0 : 240, easing: cubicOut }}>Back</button>
    {/if}

    <button type="button" class="admin-launch" on:click={toggleAdminPanel}>{adminOpen ? 'Close' : 'Admin'}</button>

    {#if !adminOpen && (gameWishlistStorageError || gameWishlistLoadError || gameWishlistSyncError || gameWishlistConflicts.length || localWishlistConflicts.length || serverWishlistConflicts.length || Object.keys(localWishlistSyncErrors).length || Object.keys(unreadableWishlistStorage).length || Object.keys(localWishlistStorageErrors).length)}
      <div class="wishlist-sync-banner" role="status">
        <span>{localWishlistConflicts.length || serverWishlistConflicts.length || Object.keys(localWishlistSyncErrors).length || Object.keys(unreadableWishlistStorage).length || Object.keys(localWishlistStorageErrors).length ? 'Wish list needs attention.' : 'Game wish list needs attention.'}</span>
        <button type="button" on:click={() => (adminOpen = true)}>Review</button>
      </div>
    {/if}

    {#if isAdmin}
      <div class="admin-toolbar">
        {#if stage === 'console'}
          {#if libraryView === 'wishlist'}
            <button type="button" on:click={startAddItem} transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}>Add Console to Wish List</button>
          {/if}
          <button type="button" on:click={() => openAdminMode('systems')} transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}>Manage Systems</button>
        {/if}
        {#if stage === 'library'}
          <button type="button" on:click={startAddItem} transition:fade={{ duration: reducedMotion ? 0 : 320, easing: cubicOut }}>
            Add {category === 'Music' ? 'Album' : 'Game'}{libraryView === 'wishlist' ? ' to Wish List' : ''}
          </button>
        {/if}
      </div>
    {/if}

    {#if adminOpen}
  <div class="admin-overlay" role="dialog" aria-modal="true" aria-labelledby="admin-title" tabindex="-1" use:modalFocus transition:popupOverlayTransition>
    <button type="button" class="admin-backdrop" tabindex="-1" aria-hidden="true" aria-label="Close admin panel" on:click={() => (adminOpen = false)}></button>
    <div class="admin-panel" transition:popupPanelTransition>
      {#if gameWishlistStorageError || gameWishlistLoadError || gameWishlistSyncError || gameWishlistConflicts.length || localWishlistConflicts.length || serverWishlistConflicts.length || Object.keys(localWishlistSyncErrors).length || Object.keys(unreadableWishlistStorage).length || Object.keys(localWishlistStorageErrors).length}
        <div class="wishlist-sync-alert" role="alert">
          {#each WISHLIST_KINDS as kind}
            {#if unreadableWishlistStorage[kind]}
              <p>{unreadableWishlistStorage[kind]}</p>
            {/if}
          {/each}
          {#each LOCAL_WISHLIST_KINDS as kind}
            {#if localWishlistStorageErrors[kind] && !unreadableWishlistStorage[kind]}
              <p>{localWishlistStorageErrors[kind]}</p>
              <button type="button" on:click={() => refreshLocalWishlist(kind)}>Retry {kind} wish list storage</button>
            {/if}
            {#if localWishlistSyncErrors[kind]}
              <p>{localWishlistSyncErrors[kind]}</p>
              <button type="button" on:click={() => requestLocalWishlistSync(kind)}>Retry {kind} wish list sync</button>
            {/if}
          {/each}
          {#each localWishlistConflicts as entry (entry.conflict.id)}
            <div class="wishlist-sync-conflict">
              <p>{entry.kind === 'console' ? 'Console' : 'Music'} wish list conflict: {entry.conflict.wishlistId}</p>
              <details>
                <summary>Compare proposed and current versions</summary>
                <strong>Proposed change</strong>
                <pre>{JSON.stringify(entry.conflict.proposed, null, 2)}</pre>
                <strong>Current version</strong>
                <pre>{JSON.stringify(entry.conflict.current, null, 2)}</pre>
                <strong>Original version</strong>
                <pre>{JSON.stringify(entry.conflict.base, null, 2)}</pre>
              </details>
              <button type="button" on:click={() => resolveLocalWishlistConflict(entry.kind, entry.conflict.id, true)}>Keep proposed change</button>
              <button type="button" on:click={() => resolveLocalWishlistConflict(entry.kind, entry.conflict.id, false)}>Keep current version</button>
            </div>
          {/each}
          {#each serverWishlistConflicts as entry (`${entry.kind}-${entry.conflict.wishlistId}`)}
            <div class="wishlist-sync-conflict">
              <p>{entry.kind === 'console' ? 'Console' : 'Music'} server wish list conflict: {entry.conflict.wishlistId}</p>
              <details>
                <summary>Compare local and server versions</summary>
                <strong>Local change</strong>
                <pre>{JSON.stringify(entry.conflict.proposed, null, 2)}</pre>
                <strong>Server version</strong>
                <pre>{JSON.stringify(entry.conflict.current, null, 2)}</pre>
                <strong>Original version</strong>
                <pre>{JSON.stringify(entry.conflict.base, null, 2)}</pre>
              </details>
              <button type="button" on:click={() => resolveServerWishlistConflict(entry.kind, entry.conflict.wishlistId, true)}>Keep local change</button>
              <button type="button" on:click={() => resolveServerWishlistConflict(entry.kind, entry.conflict.wishlistId, false)}>Use server version</button>
            </div>
          {/each}
          {#if gameWishlistStorageError}
            <p>{gameWishlistStorageError}</p>
            {#if !unreadableWishlistStorage.games}
              <button type="button" on:click={retryGameWishlistStorage}>Retry saving locally</button>
            {/if}
          {/if}
          {#if gameWishlistLoadError}
            <p>{gameWishlistLoadError}</p>
            <button type="button" on:click={loadGameWishlistFromServer}>Retry loading wish list</button>
          {/if}
          {#if gameWishlistSyncError}
            <p>{gameWishlistSyncError}</p>
            {#if isAdmin}
              <button type="button" disabled={gameWishlistSyncing} on:click={syncGameWishlistToServer}>Retry wish list sync</button>
            {/if}
          {/if}
          {#each gameWishlistConflicts as conflict (conflict.key)}
            <div class="wishlist-sync-conflict">
              <p>Game wish list conflict: {conflict.change.item?.title ?? conflict.change.base?.title ?? conflict.change.wishlistId}</p>
              <details>
                <summary>Compare local and server versions</summary>
                <strong>Local change</strong>
                <pre>{JSON.stringify(conflict.change.item, null, 2)}</pre>
                <strong>Server version</strong>
                <pre>{JSON.stringify(conflict.current, null, 2)}</pre>
              </details>
              <button type="button" on:click={() => resolveGameWishlistConflict(conflict, true)}>Keep local change</button>
              <button type="button" on:click={() => resolveGameWishlistConflict(conflict, false)}>Use server version</button>
            </div>
          {/each}
        </div>
      {/if}
      {#if !isAdmin}
        <div class="admin-header">
          <h2 id="admin-title">Admin Access</h2>
          <button type="button" class="popup-close" aria-label="Close admin panel" on:click={() => (adminOpen = false)}>×</button>
        </div>
        <div class="admin-login">
          <label for="admin-password">Password</label>
          <input id="admin-password" type="password" bind:value={adminPassword} placeholder="Enter password..." on:keydown={(e) => e.key === 'Enter' && adminLogin()} />
          <button type="button" disabled={adminBusy} on:click={adminLogin}>{adminBusy ? 'Logging In...' : 'Log In'}</button>
          {#if adminError}
            <p class="admin-error">{adminError}</p>
          {/if}
          {#if adminMessage}
            <p class="admin-status">{adminMessage}</p>
          {/if}
        </div>
      {:else if adminMode !== 'hub' && allMediaLoadState !== 'ready'}
        <div class="admin-header">
          <h2 id="admin-title">Collection Management</h2>
          <button type="button" class="popup-close" aria-label="Close admin panel" on:click={() => (adminOpen = false)}>×</button>
        </div>
        {#if allMediaLoadState === 'loading'}
          <p role="status">Loading collection management data...</p>
        {:else}
          <p class="admin-error" role="alert">Could not load collection management data.</p>
          <button type="button" on:click={loadAllMedia}>Retry collection data</button>
        {/if}
      {:else}
        {#if adminMode === 'hub'}
          <!-- ADMIN HUB VIEW -->
          <div class="admin-header">
            <h2 id="admin-title">Admin Hub</h2>
            <button type="button" class="popup-close" aria-label="Close admin panel" on:click={() => (adminOpen = false)}>×</button>
          </div>
          
          {#if allMediaLoadState === 'loading'}
            <p role="status">Loading collection management data...</p>
          {:else if allMediaLoadState === 'error'}
            <p class="admin-error" role="alert">Could not load collection management data.</p>
            <button type="button" on:click={loadAllMedia}>Retry collection data</button>
          {/if}
          <div class="admin-hub-options">
            <button type="button" class="admin-hub-card" disabled={allMediaLoadState !== 'ready'} on:click={() => openAdminMode('systems')}>
              <h3>System Manager</h3>
              <p>Manage game consoles and gaming systems</p>
            </button>
            <button type="button" class="admin-hub-card" disabled={allMediaLoadState !== 'ready'} on:click={() => openAdminMode('library', 'games')}>
              <h3>Library Manager</h3>
              <p>Manage games and music in your collection</p>
            </button>
            <button
              type="button"
              class="admin-hub-card"
              disabled={allMediaLoadState !== 'ready'}
              on:click={() => {
                wishlistAdminSection = 'console';
                adminListPage = 0;
                resetWishlistSystemForm();
                openAdminMode('library', 'wishlists');
              }}
            >
              <h3>Wish List Manager</h3>
              <p>Manage console, game, and music wish lists</p>
            </button>
            <button type="button" class="admin-hub-card" disabled={allMediaLoadState !== 'ready'} on:click={openFetchToolsPopup}>
              <h3>Fetch Tools</h3>
              <p>Run art/details fetch jobs for libraries and wish lists with progress and error tracking.</p>
            </button>
          </div>

          {#if priceJobsError}
            <p class="admin-error" role="alert">{priceJobsError}</p>
          {:else if priceJobsBusy}
            <p role="status">Checking price jobs...</p>
          {:else if priceJobsLoaded && (priceWorkerState !== 'running' || priceJobsNeedingAttention > 0)}
            <p class="admin-error" role="status">
              {#if priceWorkerState === 'disabled'}Price enrichment is disabled. Queued jobs will not run. {/if}
              {#if priceWorkerState === 'stopped'}The price enrichment worker is not running. {/if}
              {#if priceJobsNeedingAttention > 0}{priceJobsNeedingAttention} price job{priceJobsNeedingAttention === 1 ? ' needs' : 's need'} attention.{/if}
              Open price enrichment jobs for details.
            </p>
          {/if}
          <details>
            <summary>Price enrichment jobs</summary>
            <p>New items are saved immediately; pricing is fetched separately. Status is checked when opening the hub; refresh for updates.</p>
            <button type="button" disabled={priceJobsBusy} on:click={loadPriceJobs}>Refresh job status</button>
            {#if !priceJobsBusy && priceJobsLoaded && priceWorkerState === 'running'}<p>Price worker thread is running. This does not guarantee job progress.</p>{/if}
            {#if !priceJobsBusy && priceJobsLoaded && priceJobs.length === 0}<p>No pending or failed price jobs.</p>{/if}
            {#if !priceJobsBusy && priceJobs.length}
              <ul>
                {#each priceJobs as job (job.item_id)}
                  <li>
                    Item {job.item_id}: {job.status}{job.message ? ` — ${job.message}` : ''}
                    {#if job.status === 'failed' || job.status === 'superseded'}
                      <button type="button" disabled={priceJobsBusy} on:click={() => retryPriceJob(job.item_id)}>Retry item {job.item_id}</button>
                    {/if}
                  </li>
                {/each}
              </ul>
            {/if}
          </details>

          <div class="admin-actions">
            <button type="button" class="ghost" on:click={adminLogout}>Log Out</button>
          </div>
        {:else if adminMode === 'systems'}
          <!-- SYSTEMS MANAGER VIEW -->
          <div class="admin-header">
            <button type="button" class="ghost back-to-hub" on:click={backToAdminHub}>← Hub</button>
            <h2 id="admin-title">System Manager</h2>
            <button type="button" class="popup-close" aria-label="Close admin panel" on:click={() => (adminOpen = false)}>×</button>
          </div>

          <div class="admin-layout systems-layout">
            <!-- Systems List (Left) -->
            <div class="admin-list-pane">
              <div class="systems-add-section">
                <h4>Add New System</h4>
                <div class="systems-add-row">
                  <div class="form-field">
                    <label for="new-system-name">System Name</label>
                    <input id="new-system-name" type="text" bind:value={newSystemName} placeholder="e.g., PlayStation 5" />
                  </div>
                  <div class="form-field">
                    <label for="new-system-case-type">Case Type</label>
                    <select id="new-system-case-type" bind:value={newSystemCaseType}>
                      <option value="">Auto-detect</option>
                      <option value="cartridge">Cartridge</option>
                      <option value="disc">Disc</option>
                      <option value="hybrid">Hybrid</option>
                    </select>
                  </div>
                  <div class="form-field form-field--logo">
                    <label for="new-system-logo">Logo Image</label>
                    <div class="file-input-group file-input-group--logo">
                      <input id="new-system-logo" type="file" accept="image/*" on:change={(e) => handleLogoUpload(e, true)} />
                      <span class="file-input-group-divider" aria-hidden="true"><span>or</span></span>
                      <input type="text" bind:value={newSystemIcon} aria-label="New system logo image URL" placeholder="Image URL (optional)" />
                    </div>
                    <div class="system-logo-controls">
                      <button
                        type="button"
                        class="system-logo-fetch-button"
                        disabled={systemLogoFetchBusy}
                        on:click={() => fetchSystemLogo(true)}
                      >
                        {systemLogoFetchBusy ? 'Fetching Logo...' : 'Fetch Logo'}
                      </button>
                      {#if systemLogoFetchError && canFetchSystemLogo(true)}
                        <p class="admin-error system-logo-fetch-error">{systemLogoFetchError}</p>
                      {/if}
                    </div>
                    {#if newSystemIcon}
                      <div class="logo-preview logo-preview--compact">
                        <img src={newSystemIcon} alt="Logo preview" />
                      </div>
                    {/if}
                  </div>
                  <button type="button" on:click={addSystem} disabled={systemLoadState !== 'ready'} class="add-button">Add System</button>
                </div>
              </div>

              {#if systemLoadState === 'error'}
                <div class="admin-error" role="alert">
                  Systems could not be loaded. The displayed list may be outdated; changes are blocked.
                  <button type="button" on:click={loadSystemsFromAPI}>Retry systems</button>
                </div>
              {:else if systemLoadState === 'loading'}
                <p role="status">Loading systems...</p>
              {/if}
              {#if systemError}
                <p class="admin-error">{systemError}</p>
              {/if}
              {#if systemLoadState === 'ready' && unmatchedGamePlatforms.length}
                <details class="unmatched-platforms">
                  <summary>Unmatched game platforms ({unmatchedGamePlatforms.length})</summary>
                  <p>These loaded games do not appear in a console view because their platform does not exactly match a system name. Edit their platforms in Library Manager or Wish List Manager, or re-add the matching system.</p>
                  <ul>
                    {#each unmatchedGamePlatforms as entry}
                      <li><code>{entry.platform === null ? '(no platform)' : JSON.stringify(entry.platform)}</code>: {entry.owned} owned, {entry.wanted} wish list</li>
                    {/each}
                  </ul>
                </details>
              {/if}

              <div class="systems-list" role="list">
                {#each editableSystems as system}
                  <div
                    class="systems-row"
                    role="listitem"
                    draggable={systemLoadState === 'ready'}
                    on:dragstart={(e) => handleSystemDragStart(e, system.id)}
                    on:dragover={handleSystemDragOver}
                    on:drop={(e) => handleSystemDrop(e, system.id)}
                    on:dragend={handleSystemDragEnd}
                    on:dragleave={(e) => e.preventDefault()}
                  >
                    <div class="systems-row-handle" aria-label="Drag to reorder">
                      <svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" aria-hidden="true">
                        <circle cx="6" cy="6" r="1.5" />
                        <circle cx="6" cy="12" r="1.5" />
                        <circle cx="6" cy="18" r="1.5" />
                        <circle cx="12" cy="6" r="1.5" />
                        <circle cx="12" cy="12" r="1.5" />
                        <circle cx="12" cy="18" r="1.5" />
                      </svg>
                    </div>
                    <div class="systems-row-main">
                      <div class="systems-logo-container">
                        {#if system.logoImage}
                          <img src={system.logoImage} alt={system.name} class="systems-logo" draggable="false" />
                        {:else}
                          <span class="systems-fallback">{system.shortName}</span>
                        {/if}
                      </div>
                      <div class="systems-info">
                        <strong>{system.name}</strong>
                        <small>{system.shortName}</small>
                      </div>
                    </div>
                    <div class="systems-actions">
                      <button type="button" class="edit-button" disabled={systemLoadState !== 'ready'} on:click={() => startEditSystem(system.id)}>Edit</button>
                      <button type="button" class="danger" disabled={systemLoadState !== 'ready'} on:click={() => openDeleteSystemConfirm(system)}>Remove</button>
                    </div>
                  </div>
                {/each}
              </div>
            </div>

            <!-- System Editor (Right) -->
            <div class="admin-form-pane">
              {#if editingSystemId !== null}
                <div class="systems-edit-mode">
                  <h3>Edit System</h3>
                  <div class="form-field">
                    <label for="edit-system-name">System Name</label>
                    <input id="edit-system-name" type="text" bind:value={editingSystemName} placeholder="System name" />
                  </div>
                  <div class="form-field">
                    <label for="edit-system-case-type">Case Type</label>
                    <select id="edit-system-case-type" bind:value={editingSystemCaseType}>
                      <option value="">Auto-detect</option>
                      <option value="cartridge">Cartridge</option>
                      <option value="disc">Disc</option>
                      <option value="hybrid">Hybrid</option>
                    </select>
                  </div>
                  <div class="form-field form-field--logo">
                    <label for="edit-system-logo">Logo Image</label>
                    <div class="file-input-group file-input-group--logo">
                      <input id="edit-system-logo" type="file" accept="image/*" on:change={(e) => handleLogoUpload(e, false)} />
                      <span class="file-input-group-divider" aria-hidden="true"><span>or</span></span>
                      <input type="text" bind:value={editingSystemIcon} aria-label="System logo image URL" placeholder="Image URL" />
                    </div>
                    <div class="system-logo-controls">
                      <button
                        type="button"
                        class="system-logo-fetch-button"
                        disabled={systemLogoFetchBusy}
                        on:click={() => fetchSystemLogo(false)}
                      >
                        {systemLogoFetchBusy ? 'Fetching Logo...' : 'Fetch Logo'}
                      </button>
                      {#if systemLogoFetchError && canFetchSystemLogo(false)}
                        <p class="admin-error system-logo-fetch-error">{systemLogoFetchError}</p>
                      {/if}
                    </div>
                    {#if editingSystemIcon}
                      <div class="logo-preview logo-preview--compact">
                        <img src={editingSystemIcon} alt="Logo preview" />
                      </div>
                    {/if}
                  </div>
                  <div class="form-actions">
                    <button type="button" on:click={saveEditSystem} disabled={systemLoadState !== 'ready'} class="save-button">Save</button>
                    <button type="button" on:click={cancelEditSystem} class="cancel-button">Cancel</button>
                  </div>
                </div>
              {:else}
                <div class="admin-form-empty">
                  <p>Select a system to edit, or add a new one on the left.</p>
                </div>
              {/if}
            </div>
          </div>

        {:else if adminMode === 'library'}
          <!-- LIBRARY MANAGER VIEW -->
          <div class="admin-header">
            <button type="button" class="ghost back-to-hub" on:click={backToAdminHub}>← Hub</button>
            <h2 id="admin-title">Library Manager</h2>
            <button type="button" class="popup-close" aria-label="Close admin panel" on:click={() => (adminOpen = false)}>×</button>
          </div>

          <div class="admin-tabs">
            <button 
              type="button" 
              class:active={libraryAdminTab === 'games'}
              on:click={() => setLibraryAdminTab('games')}
            >
              Games
            </button>
            <button 
              type="button" 
              class:active={libraryAdminTab === 'music'}
              on:click={() => setLibraryAdminTab('music')}
            >
              Music
            </button>
            <button
              type="button"
              class:active={libraryAdminTab === 'wishlists'}
              on:click={() => {
                libraryAdminTab = 'wishlists';
                setWishlistAdminSection('console');
              }}
            >
              Wish Lists
            </button>
          </div>

          {#if libraryAdminTab === 'wishlists'}
            <div class="admin-tabs admin-subtabs">
              <button type="button" class:active={wishlistAdminSection === 'console'} on:click={() => setWishlistAdminSection('console')}>Consoles</button>
              <button type="button" class:active={wishlistAdminSection === 'games'} on:click={() => setWishlistAdminSection('games')}>Games</button>
              <button type="button" class:active={wishlistAdminSection === 'music'} on:click={() => setWishlistAdminSection('music')}>Music</button>
            </div>
          {/if}

          <div class="admin-layout">
            <!-- Library List (Left) -->
            <div class="admin-list-pane">
              <div class="admin-list-filters">
                <input type="search" class="search-input-unified" bind:value={adminSearchQuery} placeholder={libraryAdminTab === 'wishlists' && wishlistAdminSection === 'console' ? 'Search by console...' : 'Search by title...'} />
                {#if libraryAdminTab === 'games' || (libraryAdminTab === 'wishlists' && wishlistAdminSection === 'games')}
                  <select bind:value={adminSearchPlatform} on:change={() => (adminListPage = 0)}>
                    <option value="All">All Platforms</option>
                    {#each adminConsoleOptions as platform}
                      <option value={platform}>{platform}</option>
                    {/each}
                  </select>
                {/if}
              </div>

              <div class="admin-list">
                {#if libraryAdminTab === 'wishlists'}
                  {#each activeAdminWishlistPageItems as item}
                    <div
                      class="admin-row"
                      class:active={wishlistEditingId === item.wishlistId}
                      role="button"
                      tabindex="0"
                      on:click={() => wishlistAdminSection === 'console' ? startEditWishlistConsole(item as WishlistSystemItem) : startEditWishlistMedia(item as WishlistMediaItem)}
                      on:keydown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault();
                          if (wishlistAdminSection === 'console') {
                            startEditWishlistConsole(item as WishlistSystemItem);
                          } else {
                            startEditWishlistMedia(item as WishlistMediaItem);
                          }
                        }
                      }}
                    >
                      {#if wishlistAdminSection === 'console' && (item as WishlistSystemItem).logoImage}
                        <img src={(item as WishlistSystemItem).logoImage ?? ''} alt="" class="admin-row-thumb" draggable="false" />
                      {:else if wishlistAdminSection !== 'console' && (item as WishlistMediaItem).cover_image}
                        <img src={(item as WishlistMediaItem).cover_image ?? ''} alt="" class="admin-row-thumb" draggable="false" />
                      {/if}
                      <div class="admin-row-content">
                        <strong>{wishlistAdminSection === 'console' ? (item as WishlistSystemItem).name : (item as WishlistMediaItem).title}</strong>
                        <small>
                          {#if wishlistAdminSection === 'console'}
                            {(item as WishlistSystemItem).shortName}
                          {:else}
                            {(item as WishlistMediaItem).platform ?? (item as WishlistMediaItem).artist ?? 'Unknown'}
                          {/if}
                        </small>
                      </div>
                      <div class="admin-row-actions">
                        <button type="button" on:click|stopPropagation={() => wishlistAdminSection === 'console' ? startEditWishlistConsole(item as WishlistSystemItem) : startEditWishlistMedia(item as WishlistMediaItem)}>Edit</button>
                        <button type="button" class="danger" on:click|stopPropagation={() => deleteWishlistSelection(wishlistAdminSection === 'console' ? 'console' : wishlistAdminSection, item.wishlistId, item)}>Delete</button>
                      </div>
                    </div>
                  {/each}
                {:else}
                  {#each adminPagedMedia as item}
                    {#if item.category === (libraryAdminTab === 'games' ? 'Games' : 'Music')}
                      <div
                        class="admin-row"
                        class:active={adminEditingId === item.id}
                        role="button"
                        tabindex="0"
                        on:click={() => openAdminMode('library', libraryAdminTab, item)}
                        on:keydown={(event) => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault();
                            openAdminMode('library', libraryAdminTab, item);
                          }
                        }}
                      >
                        {#if item.cover_image}
                          <img src={item.cover_image} alt="" class="admin-row-thumb" draggable="false" />
                        {/if}
                        <div class="admin-row-content">
                          <strong>{item.title}</strong>
                          <small>{item.platform ?? item.format ?? item.artist ?? 'Unknown'}</small>
                        </div>
                        <div class="admin-row-actions">
                          <button type="button" on:click|stopPropagation={() => openAdminMode('library', libraryAdminTab, item)}>Edit</button>
                          <button type="button" class="danger" on:click|stopPropagation={() => openDeleteConfirm(item)}>Delete</button>
                        </div>
                      </div>
                    {/if}
                  {/each}
                {/if}
              </div>

              {#if adminActiveTotalPages > 1}
                <div class="admin-list-pager">
                  <button type="button" on:click={() => (adminListPage = Math.max(0, adminListPage - 1))} disabled={adminListPage === 0} aria-label="Previous page">←</button>
                  <div class="admin-pager-info">{adminListPage + 1} / {adminActiveTotalPages}</div>
                  <button type="button" on:click={() => (adminListPage = Math.min(adminActiveTotalPages - 1, adminListPage + 1))} disabled={adminListPage >= adminActiveTotalPages - 1} aria-label="Next page">→</button>
                </div>
              {/if}

              <!-- Bulk Upload -->
              <div class="bulk-upload-section">
                <button
                  type="button"
                  class="bulk-upload-toggle"
                  disabled={bulkBusy}
                  on:click={() => {
                    bulkOpen = !bulkOpen;
                      resetBulkUploadState();
                  }}
                >
                  {bulkOpen ? '▲ Hide Bulk Upload' : '▼ Bulk Upload'}
                </button>
                <div class="bulk-upload-body" class:open={bulkOpen}>
                  <p class="bulk-format-hint">
                      {bulkUploadHintText(bulkSection)}
                  </p>
                  <textarea
                    class="bulk-upload-textarea"
                    bind:value={bulkText}
                    aria-label="Bulk upload entries"
                      placeholder={bulkUploadPlaceholder(bulkSection)}
                    rows="6"
                    disabled={bulkBusy}
                  ></textarea>
                  <button
                    type="button"
                    class="bulk-submit-button"
                    disabled={!bulkText.trim() || bulkBusy}
                    on:click={bulkUpload}
                  >
                      {bulkBusy ? 'Uploading...' : bulkUploadActionLabel(bulkSection)}
                  </button>
                  {#if bulkTotalCount > 0 || bulkBusy}
                    <div class="bulk-progress-panel" role="status" aria-live="polite">
                      <p>Upload: {bulkResultsContext}</p>
                      <div class="bulk-progress-track" aria-hidden="true">
                        <span class="bulk-progress-fill" style={`width: ${bulkProgressPercent}%`}></span>
                      </div>
                      <p class="bulk-progress-text">
                        {bulkStatusText || (bulkBusy ? 'Uploading...' : 'Upload complete.')}
                      </p>
                      {#if bulkErrorText}
                        <p class="bulk-progress-error">{bulkErrorText}</p>
                      {/if}
                      {#if bulkResults.some((result) => result.status === 'needs_review')}
                        <p class="bulk-progress-error">Some items need review for ambiguous matches. Resolve them below.</p>
                      {/if}
                    </div>
                  {/if}
                  {#if bulkResults.length}
                    <div class="bulk-result-list">
                      {#each bulkResults as result}
                        <div
                          class="bulk-result-item"
                          class:bulk-success={result.status === 'success'}
                          class:bulk-error={result.status === 'error'}
                          class:bulk-needs-review={result.status === 'needs_review'}
                        >
                          <span class="bulk-result-line">{result.line}</span>
                          <span class="bulk-result-msg">{result.message}</span>
                          {#if result.status === 'needs_review' && Array.isArray(result.candidates) && result.candidates.length}
                            <ul class="bulk-review-candidates">
                              {#each result.candidates as candidate}
                                <li>
                                  <button
                                    type="button"
                                    class="bulk-review-candidate"
                                    disabled={bulkBusy || result.resolving}
                                    on:click={() => resolveBulkReviewItem(result, candidate)}
                                  >
                                    {candidate.title}
                                    {#if candidate.platform}<span class="bulk-review-candidate-sub">({candidate.platform})</span>{/if}
                                    {#if candidate.artist}<span class="bulk-review-candidate-sub">({candidate.artist})</span>{/if}
                                  </button>
                                </li>
                              {/each}
                            </ul>
                          {/if}
                        </div>
                      {/each}
                    </div>
                  {/if}
                </div>
              </div>

              <!-- Bulk Add Wishlist to Library -->
              {#if libraryAdminTab === 'wishlists' && (consoleWishlist.length > 0 || gameWishlist.length > 0 || musicWishlist.length > 0 || bulkAddWishlistStatusText)}
                <div class="bulk-add-section">
                  <button
                    type="button"
                    class="bulk-add-toggle"
                    disabled={bulkAddWishlistBusy}
                    on:click={() => {
                      bulkAddWishlistResults = [];
                      bulkAddWishlistStatusText = '';
                    }}
                  >
                    {wishlistAdminSection === 'console'
                      ? `Add All Consoles (${consoleWishlist.length})`
                      : wishlistAdminSection === 'games'
                        ? `Add All Games (${gameWishlist.length})`
                        : `Add All Albums (${musicWishlist.length})`}
                  </button>
                  <div class="bulk-add-body">
                    <p class="bulk-add-description">
                      {wishlistAdminSection === 'console'
                        ? `Add all ${consoleWishlist.length} console${consoleWishlist.length !== 1 ? 's' : ''} from your wish list to the library.`
                        : wishlistAdminSection === 'games'
                          ? `Add all ${gameWishlist.length} game${gameWishlist.length !== 1 ? 's' : ''} from your wish list to the library.`
                          : `Add all ${musicWishlist.length} album${musicWishlist.length !== 1 ? 's' : ''} from your wish list to the library.`}
                    </p>
                    <button
                      type="button"
                      class="bulk-add-button"
                      disabled={bulkAddWishlistBusy || adminBusy}
                      on:click={bulkAddWishlistToLibrary}
                    >
                      {bulkAddWishlistBusy ? 'Adding...' : 'Add to Library'}
                    </button>
                    {#if bulkAddWishlistStatusText}
                      <div class="bulk-add-status" role="status" aria-live="polite">
                        <p class="bulk-add-status-text">{bulkAddWishlistStatusText}</p>
                        {#if bulkAddWishlistResults.length}
                          <div class="bulk-result-list">
                            {#each bulkAddWishlistResults as result}
                              <div class="bulk-result-item" class:bulk-success={result.status === 'success'} class:bulk-error={result.status === 'error'}>
                                <span class="bulk-result-line">{result.title}</span>
                                <span class="bulk-result-msg">{result.message}</span>
                              </div>
                            {/each}
                          </div>
                        {/if}
                      </div>
                    {/if}
                  </div>
                </div>
              {/if}
            </div>

            <!-- Library Editor (Right) -->
            <div class="admin-form-pane">
              {#if libraryAdminTab === 'wishlists' && wishlistAdminSection === 'console' && wishlistEditingId !== null}
                <form class="admin-form" on:submit|preventDefault={() => saveWishlistItem()} novalidate>
                  <h3>{wishlistSystemForm.name || 'Edit Console Wish List Item'}</h3>
                  <div class="form-field">
                    <label for="wishlist-console-name">System Name</label>
                    <input id="wishlist-console-name" type="text" bind:value={wishlistSystemForm.name} placeholder="System name" required />
                  </div>
                  <div class="form-field">
                    <label for="wishlist-console-short-name">Short Name</label>
                    <input id="wishlist-console-short-name" type="text" bind:value={wishlistSystemForm.shortName} placeholder="PS5" />
                  </div>
                  <div class="form-field">
                    <label for="wishlist-console-logo">Logo Text</label>
                    <input id="wishlist-console-logo" type="text" bind:value={wishlistSystemForm.logo} placeholder="PS5" />
                  </div>
                  <div class="form-field">
                    <label for="wishlist-console-case">Case Type</label>
                    <select id="wishlist-console-case" bind:value={wishlistSystemForm.caseType}>
                      <option value="">Auto-detect</option>
                      <option value="cartridge">Cartridge</option>
                      <option value="disc">Disc</option>
                      <option value="hybrid">Hybrid</option>
                    </select>
                  </div>
                  <div class="form-field">
                    <label for="wishlist-console-logo-image">Logo Image URL</label>
                    <input id="wishlist-console-logo-image" type="text" bind:value={wishlistSystemForm.logoImage} placeholder="https://..." />
                  </div>
                  <div class="form-actions">
                    <button type="submit" disabled={adminBusy}>Save Wish List Item</button>
                    {#if wishlistCreating}
                      <button type="button" class="ghost" disabled={adminBusy} on:click={() => saveWishlistItem(true)}>Save &amp; Add Another</button>
                    {/if}
                    <button type="button" on:click={resetWishlistSystemForm}>Clear</button>
                  </div>
                  {#if adminError}
                    <p class="admin-error">{adminError}</p>
                  {/if}
                  {#if adminMessage}
                    <p class="admin-status">{adminMessage}</p>
                  {/if}
                </form>
              {:else if libraryAdminTab === 'wishlists' && wishlistAdminSection !== 'console' && wishlistEditingId !== null}
                <form class="admin-form" on:submit|preventDefault={() => saveWishlistItem()} novalidate>
                  <h3>{adminForm.title || 'Edit Wish List Item'}</h3>
                  <p class="admin-step">1. Identify the {adminForm.category === 'Games' ? 'game' : 'album'}</p>
                  {@render adminTitleField()}
                  {@render adminMetadataFields()}
                  {#if adminForm.category === 'Games' || adminForm.category === 'Music'}
                    <PriceEditionFields
                      category={adminForm.category}
                      title={adminForm.title}
                      owner={adminForm.category === 'Games' ? adminForm.platform : adminForm.artist}
                      tags={adminForm.tags}
                      priceDataJson={!wishlistCreating && isWishlistMediaItem(adminContextItem) ? adminContextItem.price_data_json : null}
                      bind:ownedEdition={adminForm.ownedEdition}
                      bind:manualPrices={adminForm.manualPrices}
                      bind:forgetListing={adminForm.forgetListing}
                      settings={adminForm.priceSettings}
                      onSettings={(value) => (adminForm.priceSettings = value)}
                      showTarget
                    />
                  {/if}
                  <p class="admin-step">3. Review artwork and save</p>
                  {@render adminLoadedArtFields()}
                  <div class="form-actions">
                    <button type="submit" disabled={adminBusy}>{wishlistCreating ? 'Create Wish List Item' : 'Save Changes'}</button>
                    {#if wishlistCreating}
                      <button type="button" class="ghost" disabled={adminBusy} on:click={() => saveWishlistItem(true)}>Save &amp; Add Another</button>
                    {/if}
                    <button type="button" on:click={() => { wishlistEditingId = null; adminContextItem = null; }}>Clear</button>
                  </div>
                  {#if adminError}
                    <p class="admin-error">{adminError}</p>
                  {/if}
                  {#if adminMessage}
                    <p class="admin-status">{adminMessage}</p>
                  {/if}
                </form>
              {:else if adminEditingId !== null}
                <form class="admin-form" on:submit|preventDefault={() => saveAdminItem()} novalidate>
                  <h3>{adminContextItem?.title ?? 'Edit Item'}</h3>
                  <p class="admin-step">1. Identify the {adminForm.category === 'Games' ? 'game' : 'album'}</p>
                  {@render adminTitleField()}
                  {@render adminMetadataFields()}
                  {#if adminForm.category === 'Games' || adminForm.category === 'Music'}
                    <PriceEditionFields
                      category={adminForm.category}
                      title={adminForm.title}
                      owner={adminForm.category === 'Games' ? adminForm.platform : adminForm.artist}
                      tags={adminForm.tags}
                      priceDataJson={(allMedia.find((entry) => entry.id === adminForm.id) ?? adminContextItem)?.price_data_json}
                      bind:ownedEdition={adminForm.ownedEdition}
                      bind:manualPrices={adminForm.manualPrices}
                      bind:forgetListing={adminForm.forgetListing}
                      settings={adminForm.priceSettings}
                      onSettings={(value) => (adminForm.priceSettings = value)}
                    />
                  {/if}
                  <p class="admin-step">3. Review artwork and save</p>
                  {@render adminLoadedArtFields()}
                  <div class="form-actions">
                    <button type="submit" disabled={adminBusy}>{adminEditingId === -1 ? 'Create Item' : 'Save Changes'}</button>
                    {#if adminEditingId === -1}
                      <button type="button" class="ghost" disabled={adminBusy} on:click={() => saveAdminItem(true)}>Save &amp; Add Another</button>
                    {/if}
                    <button type="button" on:click={() => { adminEditingId = null; adminContextItem = null; }}>Clear</button>
                  </div>

                  {#if adminError}
                    <p class="admin-error">{adminError}</p>
                  {/if}
                  {#if adminMessage}
                    <p class="admin-status">{adminMessage}</p>
                  {/if}
                </form>
              {:else}
                <div class="admin-form-empty">
                  <p>
                    {#if libraryAdminTab === 'wishlists'}
                      Select a wish list item to edit, or create a new one.
                    {:else}
                      Select an item from the list to edit, or click the button below to create a new one.
                    {/if}
                  </p>
                  <button type="button" on:click={() => {
                    if (libraryAdminTab === 'wishlists' && wishlistAdminSection === 'console') {
                      resetWishlistSystemForm();
                      wishlistEditingId = 'new';
                      wishlistCreating = true;
                      return;
                    }
                    startNewAdminMediaItem();
                  }}>Create New {libraryAdminTab === 'wishlists' ? (wishlistAdminSection === 'console' ? 'Console' : wishlistAdminSection === 'games' ? 'Game' : 'Album') : libraryAdminTab === 'games' ? 'Game' : 'Album'}</button>
                  {#if adminError}
                    <p class="admin-error">{adminError}</p>
                  {/if}
                  {#if adminMessage}
                    <p class="admin-status">{adminMessage}</p>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}

        {#if isAdmin && adminMode !== 'library' && adminError}
          <p class="admin-error">{adminError}</p>
        {/if}
        {#if isAdmin && adminMode !== 'library' && adminMessage}
          <p class="admin-status">{adminMessage}</p>
        {/if}
      {/if}
    </div>
  </div>
{/if}

{#if fetchToolsOpen}
  <div class="fetch-tools-overlay" role="dialog" aria-modal="true" aria-label="Fetch tools" tabindex="-1" use:modalFocus transition:popupOverlayTransition>
    <button type="button" class="fetch-tools-backdrop" tabindex="-1" aria-hidden="true" aria-label="Close fetch tools" on:click={closeFetchToolsPopup}></button>
    <div class="fetch-tools-panel" transition:popupPanelTransition>
      <div class="admin-header">
        <h2>Fetch Tools</h2>
        {#if fetchToolsBusy}
          <button type="button" class="ghost" on:click={cancelFetchToolsOperation}>Cancel</button>
        {/if}
        <button type="button" class="popup-close" aria-label="Close fetch tools" on:click={closeFetchToolsPopup}>×</button>
      </div>
      <div class="fetch-tools-list">
        {#each fetchToolEntries as tool}
          <section class="fetch-tool-row" aria-label={tool.title}>
            <div class="fetch-tool-copy">
              <h3>{tool.title}</h3>
              <p>{tool.description}</p>
            </div>
            <div class="fetch-tool-actions">
              {#if tool.key === 'gameArt' || tool.key === 'gameDetails' || tool.key === 'gamePrice'}
                <label class="fetch-tool-scope">
                  <span>Library</span>
                  <select bind:value={fetchToolConsoleScopes[tool.key]} disabled={fetchToolsBusy || fetchToolStates[tool.key].running}>
                    <option value="all">All game libraries + wish list</option>
                    <optgroup label="Single Console">
                      {#each adminConsoleOptions as consoleName}
                        <option value={consoleName}>{consoleName} library only</option>
                      {/each}
                    </optgroup>
                  </select>
                </label>
              {/if}
              <button
                type="button"
                class="fetch-tool-button fetch-tool-button--empty"
                on:click={() => runFetchTool(tool.key, false)}
                disabled={fetchToolsBusy || fetchToolStates[tool.key].running}
              >{fetchToolStates[tool.key].running && fetchToolStates[tool.key].runningAction === 'empty' ? 'Running' : 'Fetch Empty Only'}</button>
              <button
                type="button"
                class="fetch-tool-button fetch-tool-button--all ghost"
                on:click={() => runFetchTool(tool.key, true)}
                disabled={fetchToolsBusy || fetchToolStates[tool.key].running}
              >{fetchToolStates[tool.key].running && fetchToolStates[tool.key].runningAction === 'all' ? 'Running' : 'Re-fetch All'}</button>
            </div>
            {#if tool.key === 'gamePrice' || tool.key === 'musicPrice'}
              <div class="fetch-tool-stale">
                <label>Older than
                  <input type="number" min="1" max="365" step="1" bind:value={priceStaleDays} aria-label="{tool.title}: days before a price is out of date" />
                  days</label>
                <button
                  type="button"
                  class="fetch-tool-button ghost"
                  on:click={() => runFetchTool(tool.key, true, Math.max(1, Number(priceStaleDays) || 30))}
                  disabled={fetchToolsBusy || fetchToolStates[tool.key].running}
                >{fetchToolStates[tool.key].running && fetchToolStates[tool.key].runningAction === 'stale' ? 'Running' : 'Fetch Out of Date'}</button>
                <p>{priceRunSummary(tool.key, priceStaleDays, tool.key === 'gamePrice' ? fetchToolConsoleScopes[tool.key] ?? 'all' : 'all', allMedia, gameWishlist, musicWishlist)}</p>
                <p>{providerSummary(tool.key, pricingStatus)}</p>
              </div>
            {/if}
            <div class="fetch-tool-state" aria-live="polite">
              <p class="fetch-tool-status">{fetchToolStates[tool.key].statusText || 'Idle.'}</p>
              {#if fetchToolStates[tool.key].running || fetchToolStates[tool.key].showProgress}
                <div class="fetch-tool-progress-track" aria-hidden="true">
                  <span class="fetch-tool-progress-fill" style={`width: ${fetchToolStates[tool.key].progress}%;`}></span>
                </div>
              {/if}
              {#if fetchToolStates[tool.key].errorText}
                <p class="fetch-tool-error">{fetchToolStates[tool.key].errorText}</p>
              {/if}
              {#if fetchToolStates[tool.key].activity.length}
                <div class="bulk-result-list fetch-tool-result-list">
                  {#each fetchToolStates[tool.key].activity as result (result.key)}
                    <div
                      class="bulk-result-item fetch-tool-result-item"
                      class:bulk-success={result.status === 'success'}
                      class:bulk-error={result.status === 'error'}
                      class:fetch-tool-result-running={result.status === 'running'}
                    >
                      <span class="bulk-result-line">{result.line}</span>
                      <span class="bulk-result-msg">{result.message}</span>
                    </div>
                  {/each}
                </div>
              {/if}
            </div>
          </section>
        {/each}
        <CollectionValuePanel {apiPath} token={adminToken} />
      </div>
    </div>
  </div>
{/if}


    <div class="footer">
      <p class="footer-content">
        <img src={SITE_LOGO_SRC} alt="The Avenoir Collection" class="footer-brand-logo" draggable="false" />
        <span class="footer-delimiter">|</span>
        <span>&copy; 2026 ALEX PRITT</span>
      </p>
    </div>
  </div>
{/if}
