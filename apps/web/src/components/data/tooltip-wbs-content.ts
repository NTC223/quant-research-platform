export type TooltipWbsLink = {
  href: string;
  label?: string;
};

export type TooltipWbsEntry = {
  header: string;
  link?: TooltipWbsLink;
  description: string;
};

export const TOOLTIP_WBS_CONTENT: Record<string, TooltipWbsEntry> = {
  sharpe: {
    header: 'Sharpe',
    link: { href: '' },
    description:
      'Average measure of risk-adjusted returns; Sharpe = Avg. Annualized Returns / Annualized Std. Dev. of Returns',
  },
  turnover: {
    header: 'Turnover',
    link: { href: '' },
    description: 'Average measure of daily trading activity; Turnover = Value Traded / Value Held',
  },
  fitness: {
    header: 'Fitness',
    link: {
      href: '/learn/documentation/interpret-results/parameters-simulation-results#fitness',
    },
    description:
      'Hybrid metric that indicates overall performance. Higher values indicate better performance. Fitness = Sharpe * Sqrt( Abs( Returns ) / Max( Turnover, 0.125 ) )',
  },
  returns: {
    header: 'Returns',
    link: { href: '' },
    description:
      'Annualized average gain or loss as a fraction of the invested amount. In WorldQuant BRAIN the invested amount is equal to half the book size',
  },
  drawdown: {
    header: 'Drawdown',
    link: { href: '' },
    description:
      'Drawdown is the largest reduction in PnL during a given period, expressed as a percentage.',
  },
  margin: {
    header: 'Margin',
    link: { href: '' },
    description:
      'Average gain or loss per dollar traded; calculated as PnL divided by total dollars traded in a given time period',
  },
  'matching-classification': {
    header: 'Matching Classification',
    description: 'Classification Single Data Set Alpha matches',
  },
  'correlation-max': {
    header: 'Self Correlation',
    link: { href: '' },
    description:
      'Maximum Pearson correlation coefficient from comparing a given alpha to all other alphas submitted by the same user',
  },
  'correlation-min': {
    header: 'Self Correlation',
    link: { href: '' },
    description:
      'Minimum Pearson correlation coefficient from comparing a given alpha to all other alphas submitted by the same user',
  },

  language: {
    header: 'Language',
    description: 'Coding language in which the alpha expression is written',
  },
  'instrument-type': {
    header: 'Instrument Type',
    link: { href: '' },
    description: 'Type of financial instrument traded',
  },
  region: {
    header: 'Region',
    link: { href: '' },
    description: 'Set of instruments based on common geography, trading hours, and other attributes',
  },
  delay: {
    header: 'Delay',
    link: { href: '' },
    description:
      'Delay=1 alphas trade in the morning using data from yesterday; Delay=0 alphas trade in the evening using data from today',
  },
  universe: {
    header: 'Universe',
    link: { href: '' },
    description: 'Subset of region based on liquidity; smaller universes are more liquid',
  },
  neutralization: {
    header: 'Neutralization',
    link: { href: '' },
    description: 'Adjust alpha weights such that they sum to zero within each group of the selected type',
  },
  decay: {
    header: 'Decay',
    link: { href: '' },
    description:
      'Sets input data equal to a linearly decreasing weighted average of that data over the past selected number of days',
  },
  truncation: {
    header: 'Truncation',
    link: { href: '' },
    description: 'Maximum daily weight of each instrument',
  },
  pasteurization: {
    header: 'Pasteurization',
    link: { href: '' },
    description: 'Replaces operator input values with NaN for instruments not in the universe',
  },
  'unit-handling': {
    header: 'Unit Handling',
    description: 'Raises a warning when incompatible units are used in an operator',
  },
  'nan-handling': {
    header: 'Nan Handling',
    link: { href: '' },
    description:
      'Allows aggregation operators to output numeric values when input values are NaN for a given instrument and date',
  },
  'test-period': {
    header: 'Test period',
    description:
      'Allows subset of PnL to be hidden as a validation period. This PnL can still be viewed by clicking the "Show test period" button',
  },
};
