import { Component, type ErrorInfo, type ReactNode } from 'react';
import { View } from 'react-native';
import { Button } from '@/components/ui/Button';
import { Text } from '@/components/ui/Text';

// Class component on purpose: error boundaries cannot be written as hooks. It has no theme access, so it uses fixed colours.
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error, info: ErrorInfo) { if (__DEV__) console.warn('Screen crashed:', error.message, info.componentStack?.slice(0, 200)); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 16, backgroundColor: '#F7F8FB' }}>
        <Text variant="heading" style={{ color: '#0F172A', textAlign: 'center' }}>Something went wrong</Text>
        <Text style={{ color: '#475569', textAlign: 'center' }}>The screen could not be shown. Your data is safe.</Text>
        <Button title="Try again" onPress={() => this.setState({ failed: false })} />
      </View>
    );
  }
}
