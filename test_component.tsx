import React from 'react';

export const MyComponent = (props: any) => {
    const rawData = props.userData; 
    
    // Performance bottleneck: No useMemo
    const processedData = rawData.map((item: any) => item.value * 2);

    // Security issue: dangerouslySetInnerHTML with un-sanitized data
    return (
        <div>
            <h2>Data</h2>
            <div dangerouslySetInnerHTML={{ __html: props.untrustedHtml }} />
        </div>
    );
};
