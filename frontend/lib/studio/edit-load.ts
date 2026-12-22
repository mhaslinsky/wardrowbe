export type EditLoadPhase =
  | 'loading'
  | 'missing'
  | 'error'
  | 'ready';

export interface EditLoadInputs {
  isLoading: boolean;
  isError: boolean;
  errorStatus: number | null;
  hasData: boolean;
  editLoaded: boolean;
}

export function computeEditLoadPhase(input: EditLoadInputs): EditLoadPhase {
  if (input.editLoaded) return 'ready';
  if (input.isError) {
    return input.errorStatus === 404 ? 'missing' : 'error';
  }
  if (input.isLoading) return 'loading';
  if (input.hasData) {
    return 'loading';
  }
  return 'missing';
}
