$(function() {
var filing_date = [], num_purchases = [], num_sales = [], val_purchases = [], val_sales = [], header, comment = /^#/, x;
var seriesOptions = [],
	yAxisOptions = [],
	seriesCounter = 0,
	names = ['ps_data'],
	colors = Highcharts.getOptions().colors;

$.each(names, function(i, name) {
	
	$.get(name +'.csv', function(csv, state, xhr) {
		
		// inconsistency
		if (typeof csv != 'string') {
			csv = xhr.responseText;
		} 
	
		// parse the CSV data
		
		$.each(csv.split('\n'), function(i, line){
		    if (!comment.test(line)) {
			if (!header) {
			    header = line.split('\t');
			}
			else {
			    var point = line.split('\t');
			    
			    x = Date.UTC('20'+point[0].substr(0,2), point[0].substr(2,2) - 1, point[0].substr(4,2));
			    filing_date.push(x);
			    if (point.length > 1) {
				num_purchases.push([x, parseInt(point[1])]);
				num_sales.push([x, parseInt(point[2])]);
				val_purchases.push(parseInt(point[3]));
				val_sales.push(parseInt(point[4]));
			    }
			}
		    }
		});
		
		// create one y axis for each series in order to be able to compare them
		yAxisOptions[i] = {
			alternateGridColor: null,
			gridLineWidth: i ? 0 : 1, // only grid lines for the first series
			opposite: i ? true : false,
			minorGridLineWidth: 0,
			title: {
				text: 'Purchases vs. Sales',
				style: {
					color: colors[i]
				}
			},
			lineWidth: 2,
			lineColor: colors[i],
			min: 0
		};
		
		// As we're loading the data asynchronously, we don't know what order it will arrive. So
		// we keep a counter and create the chart when all the data is loaded. 
		seriesCounter++;
		
		if (seriesCounter == names.length) {
			createChart();
		}
	});
});



// create the chart when all data is loaded
function createChart() {
			
	chart = new Highcharts.StockChart({
	    chart: {
		renderTo: 'container',
		alignTicks: false
	    },
	    
	    rangeSelector: {
		selected: 4
	    },
	    
	    title: {
		text: 'Daily Purchase/Sale Filings for Officers/Directors'
	    },
	    
	    xAxis: {
		type: 'datetime',
		maxZoom: 14 * 24 * 3600000, // fourteen days
		title: {
		    text: null
		}
	    },
	    yAxis: yAxisOptions,
	    
	    series: [{
name: 'Purchases',
data: num_purchases
}, {
name: 'Sales',
data: num_sales
}],

credits: {
href: 'http://openinsider.com',
text: 'OpenInsider.com'
},

legend: {
enabled: true,
align: 'right',
backgroundColor: '#FCFFC5',
borderColor: 'black',
borderWidth: 2,
layout: 'vertical',
verticalAlign: 'top',
y: 100,
shadow: true
}
	});
}

});
