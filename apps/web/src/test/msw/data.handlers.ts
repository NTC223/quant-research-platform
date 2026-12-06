import { http, HttpResponse } from 'msw';

export const dataFieldsFixture = {
  categories: [
    { name: 'Fundamental', fields: 1, regions: ['USA'] },
    { name: 'Price Volume', fields: 2, regions: ['USA'] },
  ],
  fields: [
    { name: 'assets', description: 'Total assets', type: 'Matrix', unit: 'USD', category: 'Fundamental' },
    { name: 'close', description: 'Closing price', type: 'Matrix', unit: 'USD', category: 'Price Volume' },
    { name: 'volume', description: 'Shares traded', type: 'Matrix', unit: 'shares', category: 'Price Volume' },
  ],
};

export const dataHandlers = [http.get('*/api/v1/data/fields', () => HttpResponse.json(dataFieldsFixture))];
