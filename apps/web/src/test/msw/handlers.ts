import { adminsHandlers } from './admins.handlers';
import { alphasHandlers } from './alphas.handlers';
import { authHandlers } from './auth.handlers';
import { challengeHandlers } from './challenge.handlers';
import { communityHandlers } from './community.handlers';
import { dataHandlers } from './data.handlers';
import { leaderboardHandlers } from './leaderboard.handlers';
import { profileHandlers } from './profile.handlers';
import { requestsHandlers } from './requests.handlers';
import { simulationsHandlers } from './simulations.handlers';
import { submissionHandlers } from './submission.handlers';

export const handlers = [
  ...adminsHandlers,
  ...alphasHandlers,
  ...authHandlers,
  ...challengeHandlers,
  ...communityHandlers,
  ...dataHandlers,
  ...leaderboardHandlers,
  ...profileHandlers,
  ...requestsHandlers,
  ...simulationsHandlers,
  ...submissionHandlers,
];

export { alphaListFixture } from './alphas.handlers';
