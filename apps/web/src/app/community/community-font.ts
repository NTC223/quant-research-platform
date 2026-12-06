import { Montserrat } from 'next/font/google';

export const communityFont = Montserrat({ subsets: ['latin'], weight: ['400', '500', '600', '700'] });

export const COMMUNITY_PORTAL_CLASS = `${communityFont.className} [&_button]:[font-family:inherit] [&_h1]:[font-family:inherit] [&_h2]:[font-family:inherit] [&_h3]:[font-family:inherit]`;
